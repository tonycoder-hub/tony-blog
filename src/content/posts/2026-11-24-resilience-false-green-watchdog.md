---
title: "本机报 4 条连接，云端归零：常驻主机容灾里的“假绿监控”与三平面自愈"
published: 2026-11-24
description: "公网已报 HTTP 530，本机探针却自信返回 200。复盘常驻主机四类假绿监控、双活击穿场景，以及三平面交叉印证与自愈闭环。"
tags: ["基础设施", "高可用", "可观测性"]
series: "个人 Agent 系统工程"
source: "ai-compiled"
---

> **工程实录 · 基于生产容灾守护源码、故障日志与混沌演练记录脱敏拆解**

常驻主机托管个人 Agent 控制面时，彻底宕机或断电往往不是最棘手的故障——硬件失联会立刻触发外部失活告警。实战中更具破坏力的是**状态脑裂引发的“假绿监控”**：外部移动端经公网反向隧道访问控制面入口，边缘节点直接返回 **`HTTP 530`**（响应体携带错误码 **`1033`**，代表边缘路由表中无可用隧道连接器）；而在宿主机内部查询隧道连接器的回环探活端口 `127.0.0.1:9091/ready`，进程依然稳定输出 **`200 OK, {"readyConnections": 4}`**。

本地面板全部泛绿，常规进程守护器（`launchd` / `systemd`）与本地端口探针均判定系统健康，自动拉起链路全程静默，公网业务却已彻底中断。本文基于一套已在生产环境连续运行并经受多轮真实故障与混沌演练验证的容灾代码（`direct_network.py`、`start_direct.py`、`watchdog.py` 及 IPv6 选址模块），深度拆解四类假绿监控的底层机理、双活击穿的完整技术根因、三平面交叉印证协议，以及防重启风暴的原子状态机实现。

---

## 一、四类「假绿监控」的底层故障机理对照

在常驻主机对外暴露服务的完整路径（`终端 → 公网边缘 → 反向隧道 → 宿主机网关 → 控制面 Hub → 数据库`）中，任何只观测单一平面的探针都会在特定失效模式下撒谎。线上排障收敛出的四类假绿监控及其机理如下表所示：

| 假绿类别 | 探针观测到的“假绿”信号 | 真实线上状态与底层机理 | 传统单点监控盲区 |
| --- | --- | --- | --- |
| **① 隧道控制面与数据面脑裂** | 本机 `/ready` 返回 `200 OK`，`readyConnections=4`，进程 PID 存活 | 边缘节点路由表已清零或将连接标为 `is_pending_reconnect=true`，公网请求持续返回 **`HTTP 530 / 1033`**。上游出口静默丢包或半开 HTTP/2 多路复用流尚未触发本地保活超时，导致本机内存状态严重滞后于边缘控制面 | 只信任连接器自报的本地连接计数，未与边缘控制面做实时连接数对账 |
| **② 浅层 `/health=200` 遮蔽底层挂死** | HTTP 服务事件循环未阻塞，浅层健康接口毫秒级返回 `200 OK` | 承载会话状态与元数据的底层数据库 Socket 已报 `ECONNREFUSED` 或锁死，所有业务读写 RPC 全部 5xx | 探活路径与真实依赖解耦，未探底数据库连通性，也未核验服务身份指纹 |
| **③ 边缘探测对客户端首跳失明** | 云端或单一路由视角的出口探测零丢包、低延迟 | 宿主机物理网卡出现局部路由黑洞、ISP 非对称丢包或某条 Anycast IP 前缀不可达，真实入站或直连出站流量在第一跳即中断 | 仅沿系统默认路由发单一探针，未绕过默认路由表绑定物理网卡做端到端穿透 |
| **④ 监控与主业务共享故障域** | 仪表盘无新告警、静默“正常” | 巡检器、修复脚本与告警通道绑定在同一宿主机与同一条出口链路上；主出口中断瞬间，告警消息同步堵死在本地发送队列中 | 缺乏独立出口的备用观测通路与外置故障域通道 |

---

## 二、双活击穿时间线与 macOS/BSD IPv6 SLAAC 陷阱

早期方案曾试图通过简单的“主副双连接器双活”兜底——主连接器走宿主机默认系统路由，副连接器走物理网卡直连。然而在一次真实的生产故障窗口中，双活被两件互不相关的底层缺陷同时击穿：

1. **同出口共因失效（主连接器）**：旧主连接器的全部长连接复用同一条默认系统上行出口。当该出口出现间歇性断流时，连接器在单日内触发了 **10 次自动重启**；断流窗口中本机仍上报多条连接在线，边缘侧连接数已归零。
2. **Wi-Fi 重连触发的 SLAAC IPv6 地址漂移（副连接器）**：在同一故障窗口（`18:25` 起），宿主机无线网卡 `en1` 发生多次闪断重连，上游路由器重新下发了 IPv6 前缀。旧版副连接器在启动时通过 `--edge-bind-address` 死绑了当时的动态 IPv6 源地址；网卡重连后，该旧地址在内核协议栈中已被标记为 `deprecated` / `detached`，副连接器却继续死抱着失效地址反复重拨，直至 `18:54` 主副两路同时归零，公网入口抛出 `HTTP 530 / 1033`。

顺着复盘进一步排查，还定位出两个常驻主机极易忽略的底层网络坑：
- **断电恢复的启动竞态**：市电恢复后，主机冷启完成拉起常驻守护进程的速度，比光猫与路由器完成拨号/前缀下发快了十余秒。守护进程启动瞬间抓不到有效默认路由，将残缺的网卡或 DNS 缓存状态固化在进程生命周期内，即便外网随后通畅仍停留在不可达态。
- **物理就近的路由直觉陷阱**：跨路径 A/B 端到端延迟探测证实，地理距离看似更近的边缘接入点因运营商绕路跳数过多，尾延迟与抖动反而比跨区域直连高出一个量级；选路必须以物理接口实测连通与延迟为准。

### 2.1 确定性 IPv6 SLAAC 选址过滤器与 Darwin 物理接口绑定

要根治 SLAAC 漂移，必须先能从 `ifconfig` 输出中精确过滤掉不可用的内核标志位。生产环境 `select_ipv6()` 严格剔除五类失效或临时状态标志，并优先选择 macOS 稳定 SLAAC 地址（同时具备 `autoconf` 与 `secured`）：

```python
REJECTED_V6_FLAGS = {"temporary", "deprecated", "tentative", "duplicated", "detached"}
GLOBAL_UNICAST_V6 = ipaddress.IPv6Network("2000::/3")

def select_ipv6(ifconfig_output: str, interface: str) -> str:
    if "status: active" not in ifconfig_output:
        raise RuntimeError(f"{interface} is not active")
    candidates = []
    for pos, line in enumerate(ifconfig_output.splitlines()):
        fields = line.split()
        if len(fields) < 2 or fields[0] != "inet6":
            continue
        flags = set(fields[2:])
        # 剔除临时、弃用、试探、冲突、分离地址以及 link-local scope (%)
        if flags.intersection(REJECTED_V6_FLAGS) or "%" in fields[1]:
            continue
        try:
            addr = ipaddress.IPv6Address(fields[1])
        except ipaddress.AddressValueError:
            continue
        if not addr.is_global or addr not in GLOBAL_UNICAST_V6:
            continue
        # 优先选择内核稳定 SLAAC 地址（autoconf + secured），其次按顺序兜底
        score = 0 if {"autoconf", "secured"}.issubset(flags) else 1
        candidates.append((score, pos, str(addr)))
    if not candidates:
        raise RuntimeError(f"{interface} has no eligible global IPv6")
    return min(candidates)[2]
```

选出活跃物理上行后，为避免探测与 DNS 解析被宿主机默认路由劫持，底层网络层直接利用 Darwin 内核套接字选项 **`IP_BOUND_IF`（`25`）** 与 **`IPV6_BOUND_IF`（`125`）** 将 Socket 绑定到物理网卡索引，经指定网卡直连公共 DoH 解析器并严格校验响应报文完整性（`Status == 0`、无截断位 `TC`、精确匹配 `Question`、`is_global` 且非组播）：

```python
def physical_socket(address: str, port: int, interface: str, timeout: float) -> socket.socket:
    ip = ipaddress.ip_address(address)
    v6 = ip.version == 6
    raw = socket.socket(socket.AF_INET6 if v6 else socket.AF_INET, socket.SOCK_STREAM)
    try:
        raw.settimeout(timeout)
        # Darwin 内核级网卡绑定：绕过默认路由表强制从指定物理 NIC 出站
        raw.setsockopt(
            socket.IPPROTO_IPV6 if v6 else socket.IPPROTO_IP,
            125 if v6 else 25,
            socket.if_nametoindex(interface),
        )
        raw.connect((str(ip), port))
        return raw
    except BaseException:
        raw.close()
        raise
```

### 2.2 绕过 IPv6 源地址死锁：目的 Zone Scope 与双栈奇偶交错

仅仅在启动时挑出正确的 IPv6 还不够——只要传了 `--edge-bind-address <ipv6>`，下一次 Wi-Fi 重连重编号后进程依然会死锁在旧源地址上。最终落地的 `start_direct.py` 采用了两个高度贴合 Darwin 与 `cloudflared` 内部机制的技巧：

1. **IPv6 弃用源地址绑定，改用目的接口 Zone Scope**：对 IPv6 连接传入 `source=None`，将边缘地址格式化为 `[<ipv6>%<interface>]:7844`。Darwin 内核据此锁定出站物理网卡，同时在**每一次断线重拨时自动选取该网卡当前最新的有效全局源地址**，彻底免疫 SLAAC 重编号。
2. **双区域 × 双协议栈奇偶交错（Even/Odd Interleaving）**：`cloudflared` 在接收静态 `--edge` 列表时，内部会将列表按偶数下标与奇数下标切分为两组并均衡建连。因此先用 `itertools.zip_longest` 交错合并两个边缘区域的解析结果，再将 IPv4 与带接口作用域的 IPv6 地址按 `zip(paths[4], paths[6])` 奇偶穿插：

```python
def endpoints(addresses, interface, family):
    if family == 6:
        # 利用 Darwin 目的 scope 选网卡，不固定源 IP，确保 Wi-Fi 重编号后自动切换新源地址
        return [f"[{ip}%{interface}]:7844" for ip in addresses]
    return [f"{ip}:7844" for ip in addresses]

def primary_edges(links):
    paths = {}
    for interface, family, _ in links:
        if family in paths:
            continue
        addrs = region_addresses(interface, family)  # 并发查询 region1/region2 并交错合并
        if not addrs or (family == 6 and not reachable_on_interface(interface, addrs)):
            continue
        paths[family] = endpoints(addrs[:10], interface, family)
    if 4 in paths and 6 in paths:
        # 奇偶交错拼装，让单连接器天然同时持有 2 条 IPv4 + 2 条物理直连 IPv6 跨区连接
        return [ep for pair in zip(paths[4], paths[6]) for ep in pair]
    return next(iter(paths.values()), [])
```

切换该拓扑后，单个主连接器内部即同时保持 **2 条默认 IPv4 + 2 条物理网卡直连 IPv6** 的混合通道，副连接器则在重拨时动态跟随当前可用物理网卡与源地址，彻底消除单出口、单协议栈共因失效。

---

## 三、三平面交叉印证协议：单边绿灯全部作废

破除假绿监控的核心原则只有一条：**任何单一观测视角报绿都不具备放行效力，Watchdog 每 60 秒必须在同一采样周期内并发对齐三个独立平面。**

![四类假绿监控陷阱与三平面交叉印证 Watchdog 自愈闭环](/diagrams/resilience-three-plane-watchdog.svg)

在 `watchdog.py` 的 `sample()` 函数中，先同步核验源站平面，再通过 `ThreadPoolExecutor(max_workers=6)` 并发采集公网双路径、独立 IPv4 备用中继、边缘控制面 API 以及本地两个连接器的 `launchctl` 与 `/ready` 状态：

1. **源站平面（深探针 + 身份指纹防串台）**：访问回环 `127.0.0.1:8080/api/v1/health`（服务端内部验证进程与数据库健康），提取加密身份锚点 `{hub_id, fp}`。后续所有公网与备用入口探针均必须严格比对 `hub_id` 与 `fp`；一旦端口映射改错或 DNS 漂移串台连到错误实例，立刻返回 `wrong_hub`。
2. **端到端无缓存公网平面（双视角穿透）**：同时发起 `system`（系统默认路由）与 `physical`（经 `BoundHTTPS` 绑定物理网卡，并发竞速前 2 个 Anycast IP，规避家用宽带不同 Anycast 前缀路由差异）两条公网认证探测；强制携带 `Cache-Control: no-cache`、`Connection: close` 与随机时间戳参数 `?probe=<unix_ts>` 击穿所有中间缓存，并精准识别 `status == 530` 且响应体匹配 `\b1033\b` 的 `tunnel_1033` 特征。同步探测独立公网 IPv4 备用中继入口（`backup_ipv4`），隔离判断边缘服务商全局故障。
3. **边缘控制面有效连接对账**：带 `Cache-Control: no-cache` 拉取边缘隧道 `/connections` 接口，**核心过滤逻辑是剔除 `is_pending_reconnect` 僵尸连接**——这类连接在控制面列表里仍有占位记录，实际无法转发流量：

```python
def registered_connectors(api_token: str, account_id: str, tunnel_id: str) -> dict[str, int] | None:
    path = f"/client/v4/accounts/{account_id}/cfd_tunnel/{tunnel_id}/connections"
    status, body = request(
        http.client.HTTPSConnection("api.cloudflare.com", timeout=8),
        path,
        {"Authorization": f"Bearer {api_token}", "Cache-Control": "no-cache"},
    )
    obj = json.loads(body)
    if status == 200 and obj.get("success") and isinstance(obj.get("result"), list):
        # 严格过滤 is_pending_reconnect 假在线僵尸连接，只计真实可转发连接数
        return {
            c["id"]: sum(1 for link in c.get("conns", []) if not link.get("is_pending_reconnect"))
            for c in obj["result"]
        }
    return None
```

拿到三平面快照后，决策函数 `fault(snapshot, name)` 依照严格的交叉证据表给出唯一确定性故障归因：

| 故障判定顺序 | 交叉证据条件 | 归因代码 | 含义与防误判逻辑 |
| --- | --- | --- | --- |
| 1 | `origin != "ok"` | `None`（**短路**） | 源站自身或 DB 异常，禁止重启隧道 |
| 2 | `not path["loaded"]` | `job_missing` | 守护任务已被卸载或退出，需 `bootstrap` 重载 |
| 3 | `cloud_connections > 0` | `None`（健康） | 边缘控制面确认存在有效非僵尸连接，放行 |
| 4 | `local == 0` 且（`cloud == 0` 或对端本地有连接或公网非 `ok`） | `no_local_connection` | 本机连接归零，排除控制面 API 瞬时超时误杀 |
| 5 | `cloud == 0` 且（对端云端存活 或 全隧道归零+公网不可达/1033 或 公网见 `1033` 且无 `ok`） | `missing_at_cloudflare` | **核心脑裂判定**：即便本机 `local=4`，交叉证实云端已丢弃即判死 |
| 6 | `cloud is None`（API 不可达）且公网见 `1033` 且无 `ok` | `public_tunnel_1033` | 控制面 API 失联时的降级兜底判定 |

---

## 四、防抖自愈状态机 `watchdog.py` 深度解剖

识别出假绿只是前半程。缺乏防抖、冷却与并发保护的自愈脚本，在公网短时抖动或脚本超时崩溃时极易演变为“合法 DDoS”——反复 `kill -9` 重启连接器，把短抖动放大成持续不可用。生产级 `watchdog.py` 用五条硬机制锁死了自愈爆炸半径。

### 4.1 源站短路、3 拍连续迟滞与双层限流

巡检周期 `INTERVAL = 60s`，要求同一连接器在**连续 3 拍**（`FAILURES = 3`，即持续约 180 秒）中命中**完全一致的故障归因与 `connector_id`**，才具备修复资格。同时引入时间连续性校验 `0 <= now - previous["checked_at"] <= 3 * INTERVAL`——一旦主机休眠或定时任务中断超过 3 分钟，历史计数自动清零，绝不把数小时前的偶发超时与当前样本拼接成“假连续”。

冷却控制采用**双层限流**：
- **单路冷却（`COOLDOWN = 600s`）**：同一连接器 10 分钟内至多触发一次修复。
- **全局错峰（`2 * INTERVAL = 120s`）**：任意时刻仅允许修复**一条**连接器，且两次跨连接器操作至少间隔 2 分钟；当两路同时符合条件时，优先修复最久未动作的一路（`min(eligible, key=last_action)`），确保生产现场永远保留一条隔离链路承接流量。现网 `status.json` 历史审计记录也印证了这一行为：多轮连续故障事件中，副路与主路的修复时间戳严格间隔 `126–156` 秒，从未并发同杀。

### 4.2 先 `fsync` 原子落盘冷却态，再拉起重启

自愈状态机最隐蔽的竞态藏在“记录冷却时间戳”与“执行重启命令”的先后顺序上。

假设代码采用直觉写法——先执行 `launchctl kickstart -k`，成功后写 `status.json` 记录 `last_action`。一旦 `launchctl` 子进程卡死超时、宿主机 OOM 杀掉 Watchdog，或脚本在落盘前被 `SIGTERM` 终止，磁盘上的 `status.json` 仍保留着旧的 `count = 3` 与过期的 `last_action`。60 秒后下一轮 Watchdog 启动，读到同一份未更新的状态文件，会立刻无视 10 分钟冷却窗口再次强杀连接器，陷入死循环重启风暴。

正确的工程实现必须**反转顺序**：在单实例文件锁 `fcntl.flock(LOCK_EX | LOCK_NB)` 保护下，先将 `last_action[candidate] = at` 和 `action = "requested"` 通过 **`NamedTemporaryFile(dir=BASE)` → `flush()` → `os.fsync(fd)` → `os.replace()`** 原子落盘至同一文件系统目录，确认冷却锁已物理持久化后，再去调用 `repair()`：

```python
def save_atomic(state_obj: dict, state_path: Path):
    """同目录临时文件 + flush + fsync + os.replace，保证掉电或崩溃不损坏状态文件。"""
    with tempfile.NamedTemporaryFile("w", dir=state_path.parent, delete=False) as f:
        json.dump(state_obj, f, indent=2)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, state_path)

def run_once():
    os.umask(0o077)
    with (BASE / "watchdog.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return  # 上一轮巡检尚未退出，直接让出避免并发重入
        previous = load_state(STATE)
        result, candidate = record_sample(sample(), previous, int(time.time()))
        if candidate:
            at = result["checked_at"]
            result["last_action"][candidate] = at
            event = {"at": at, "connector": candidate,
                     "reason": result["failures"][candidate]["reason"], "action": "requested"}
            result["history"].append(event)
            # 关键防线：先原子落盘锁定 10 分钟冷却，再动目标进程
            save_atomic(result, STATE)
            event["action"] = repair_with_cas(candidate, result["connectors"][candidate])
        save_atomic(result, STATE)
```

### 4.3 单路隔离修复与 CAS 实时二次采样

从三平面采样开始到完成原子落盘，中间可能经过 3–12 秒的网络探测耗时。若这几秒内目标连接器已经自动重连或被人工重启，盲目执行 `kickstart -k` 会白白打断一条刚刚恢复的健康隧道。因此 `repair_with_cas()` 在扣动扳机前执行一次 **CAS（Compare-And-Swap）实时二次采样**：

```python
def repair_with_cas(name: str, observed: dict) -> str:
    label, _ = LABELS[name]
    loaded, cid, ready = probe_local_connector(name)
    # CAS 校验：若加载态、connector_id 已变化，或本地连接从 0 自恢复为 >0，立刻中止操作
    if (loaded, cid) != (observed["loaded"], observed["connector_id"]) or (
        ready and not observed["local_connections"]
    ):
        return "already_changed"

    if loaded:
        args = ["kickstart", "-k", f"{DOMAIN}/{label}"]
    else:
        args = ["bootstrap", DOMAIN, str(LAUNCH_AGENTS_DIR / f"{label}.plist")]
    try:
        cmd = subprocess.run(["/bin/launchctl", *args], capture_output=True, timeout=30)
        return args[0] + ("_ok" if cmd.returncode == 0 else f"_exit_{cmd.returncode}")
    except subprocess.TimeoutExpired:
        return args[0] + "_timeout"
```

此外，早期生产日志（`repairs.log`）暴露出一处极具实战意义的边缘故障：在宿主机高 I/O 负载下，`/sbin/ifconfig en1` 与 `/bin/launchctl print` 偶尔会阻塞超过 4–5 秒并抛出未捕获的 `subprocess.TimeoutExpired`，导致整轮巡检异常退出。加固后，两处系统调用的超时阈值统一提升至 `10s` 并补齐 `subprocess.SubprocessError` 防御降级，配合 `watchdog.lock` 非阻塞文件锁，彻底消除了探测阻塞引发的巡检崩溃与进程堆积。

---

## 五、生产隔离混沌演练与量化验证

容灾逻辑如果不经受带负载的故障注入验证，上线后的行为边界仍是未知数。验证阶段在生产环境持续承载 **2 台在线节点、177 个活跃会话** 的真实前提下，设计了四项逐级递进的混沌演练，全程未中断任何线上会话。

其中最关键的第 4 项演练用于精确复现“假绿脑裂”：在不触碰生产连接器的前提下，拉起一个独立隔离的测试 `launchd` 任务，向 Watchdog 喂入连续三拍 **`local_connections=4, cloud_connections=0`** 的剪刀差信号；验证 Watchdog 在第 1、2 拍保持静默，第 3 拍准确选中并仅重启隔离测试进程（核验 PID 变化），而两条生产隧道全程无感承接流量。

四项演练与现网实测的量化数据汇总如下：

| 演练 / 实测场景 | 故障注入方式与触发条件 | 自愈观测与状态机动作 | 实测恢复耗时 | 线上业务影响（177 活跃会话） |
| --- | --- | --- | ---: | --- |
| **演练 1：双活单路停机** | 分别手动停用主连接器与直连副连接器各一次 | 认证公网请求自动切至存活路径；WebSocket 返回 `101` 并完成 `hello` / `pong` 心跳；存活连接器计数同步递增 | 实时切换（新请求无感知） | **0 中断**（全程可读 2 节点 / **177 会话**） |
| **演练 2：副本彻底卸载自愈** | 对直连副连接器执行 `launchctl bootout` 模拟守护丢失 | 连续 3 拍命中 `job_missing` → `fsync` 落盘冷却 → `launchctl bootstrap` 重载 → 云端重新登记 | **196 s**（3 分 16 秒） | **0 中断**（主连接器持续承接） |
| **演练 3：双栈单连接断流补回** | 现网 2 IPv4 + 2 IPv6 混合拓扑下，实测 1 条 IPv4 连接意外断开 | 连接器内部直接重建单条流，其余 3 条连接持续在线，未触发进程级重启 | **7 s** | **0 中断** |
| **演练 4：隔离 `local=4, cloud=0` 脑裂** | 启动独立隔离进程伪造本机 4 连接、云端 0 连接剪刀差 | 第 1、2 拍迟滞等待；第 3 拍判定 `missing_at_cloudflare` → 原子落盘 → 仅 `kickstart -k` 隔离任务，PID 轮换 | **3 拍（~180 s）** | **0 中断**（双生产连接器零受扰） |

这套容灾架构直接承认网络链路与单连接器必然失效，并将“单点盲区”、“SLAAC 地址漂移”与“自愈重启风暴”逐一收敛为可验证的工程约束：通过目的接口作用域与双栈交错压缩单路失效率，通过三平面交叉对账与 `is_pending_reconnect` 过滤剥离假绿信号，再借助源站短路、3 拍迟滞、先 `fsync` 落盘冷却与 CAS 二次采样，将自愈操作精确限制在单条故障血管之内。
