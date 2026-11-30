---
title: "高并发 Agent 是一台副产物制造机：从 88% 磁盘、24ms 抢焦点到 41 台模拟器瘦身的防膨胀工程"
published: 2026-11-15
description: "多 Agent 并行跑久了，拖垮主力机的往往是副产物。复盘 88% 磁盘、24ms 抢焦点、41 台模拟器瘦身与四层 GC。"
tags: ["工程效率", "验证环境", "系统治理"]
series: "个人 Agent 系统工程"
source: "ai-compiled"
---

多路编码 Agent 长期并发运行后，真正把主力开发机拖入卡顿的往往是验证构建、设备克隆、窗口调度与上下文膨胀不断析出的副产物。一次常规巡检中，主力 macOS 工作站的数据卷占用率直接冲上 **88%**，同时触发系统负载告警：1 分钟平均负载除以核心数大于 1，可用户态 CPU 利用率并未跑满——大量线程卡在后台队列里互相争抢磁盘 I/O 与低优先级调度槽位。

逐层盘点进程树与目录体积后，账面真相远比预期触目惊心：真正合入主干的代码增量微乎其微，压垮机器的几乎全是无人回收的自动化副产物。

| 膨胀源 | 实测规模 | 落盘位置与触发方式 | 级联副作用 | 原清理脚本失灵原因 |
| :--- | :--- | :--- | :--- | :--- |
| **临时验证构建区** | `1,100+` 目录，约 **750 GiB** | 落入 `~/Documents/` 下的自动化工作目录，按任务哈希逐次建目录 | 百万级构建碎片引爆 Spotlight `mds_stores` 索引风暴；高频弹出 macOS TCC 权限拦截 | 后台 `LaunchAgent` 扫描 `~/Documents/` 触发 `PermissionError`，直接跳过整个目录 |
| **一次性克隆模拟器** | **32+ 台**，约 **98 GiB** | UI 对比脚本按 PR / commit 克隆独立 iOS 模拟器（`ephemeral-pr-*`） | 仅数据卷就吞掉近百 GiB；冷启动并发时拖高全机内存与调度延迟 | 未纳入 TTL 回收，且缺乏固定复用槽位约束 |
| **已合入旧 Worktree** | **22 个**残留目录 | 仓库旁路 worktree，每个目录独立携带构建产物与依赖缓存 | 磁盘缓慢失血，死 `git worktree` 元数据残留污染基线仓库 | 无自动化 PR 合入状态核验与祖先提交判据，不敢贸然删除 |
| **语言与容器冷缓存** | 数十 GiB | `~/Library/Caches/go-build` 与本机容器 buildx 缓存 | 长时间堆积压缩数据卷安全余量 | 仅清理不到 5% 的边缘缓存，治标不治本 |

如果不给高并发工作站配上确定性垃圾回收（GC）与防打断边界，Agent 吞吐量越高，宿主机退化越快。下面按物理磁盘、宿主机交互与端侧验证、上下文与代码文档四层，完整拆解这套系统的故障现场与源码实现。

---

## 一、物理磁盘层：拆解 `~/Documents/` 三连击与 `worktree-hygiene` 安全判据

### 1. 为什么临时构建落进 `~/Documents/` 会触发三连击

把高频生成的编译产物和验证脚本放进 macOS 的 `~/Documents/` 会同时引爆三个系统级机制：

1. **碎片体积失控**：双端验证每次拉源码、打增量包、吐中间对象文件，单次任务数百 MiB，1,100 多次累积后迅速冲到 **~750 GiB**。
2. **Spotlight 索引风暴**：`~/Documents/` 受 Spotlight 全量索引监控。百万级短命构建产物反复读写，导致 `mds_stores` 与 `mdworker_shared` 持续扫盘，且这类后台守护进程受限于后台核心池，会造成“CPU 总利用率不高、线程排队拉爆”的假象。
3. **macOS TCC 权限屏障**：TCC（Transparency, Consent, and Control）对 `~/Documents/` 实施隐私隔离。交互终端能继承授权，但注册为 `LaunchAgent` 的后台清理任务遍历该目录会直接抛出 `PermissionError`/`InterruptedError`。旧版清理任务因此屡次跳过核心膨胀区，最终只清掉不到 5% 的边缘缓存。

根治方案分两步：第一，所有临时构建与对比产物强制迁出 `~/Documents/`，统一收口到 `~/.cache/agent-verify/`，顶层自动写入 **`.metadata_never_index`** 阻断 `mds` 索引整个子树；第二，为 `/System/Volumes/Data` 划死 **300 GiB 可用空间水位红线**，并重写具备活跃进程感知与安全白名单的 `cleanup.py` 与 `worktree-hygiene`。

### 2. 防误删与防 TOCTOU 的核心代码实现

自动清理脚本最怕两件事：删掉正在运行的构建目录（竞态破坏），以及误删尚未合入或带有未提交改动的开发分支。我们的清理核心采用四项确定性防护：

- **NAS 挂载熔断**：清理周期开始前先解析 `/sbin/mount`，检测到 `smbfs`/`nfs`/`afpfs`/`webdav` 可写网络卷覆盖工作路径或匹配 NAS 标识即刻中止，绝不跨网盘扫盘；
- **活跃句柄快照（`LiveUse`）**：每 15 秒刷新一次 `/usr/sbin/lsof -nP -w -F n` 与 `/bin/ps -axo command=` 的合并结果，跳过所有仍有打开文件句柄或进程引用的目录；
- **冷子树原子复核（`cold_tree`）**：遍历子树校验 `st_dev`、`st_uid` 与 `follow_symlinks=False`，要求 `max(birthtime, mtime, ctime, atime) < cutoff`（临时验证区 TTL 72 小时），末尾二次比对 `(st_ino, st_mtime_ns)` 防止 TOCTOU 替换；
- **Worktree 五重删除判据**：后台守护进程仅做只读盘点与 `git worktree prune`，实际删除已合入 worktree 须由 `worktree-hygiene --apply`（底层调用 `wt-clean`）逐项核验。

下面是脱敏后的核心安全判据与水位线检查实现：

```python
DISK_WATERMARK_GIB = 300
VERIFY_CACHE_TTL = 72 * 3600
DISPOSABLE_SIM_NAME = re.compile(r"^ephemeral[\s_-]+pr(?:\b|[0-9#_-])", re.I)
FIXED_SIM_PREFIXES = ("Sim-Slot-", "iPhone", "iPad", "Apple ", "simslim")

def cold_tree(path: Path, cutoff: float) -> Optional[int]:
    """拒绝跨挂载、拒绝跟随符号链接、拒绝清理近期活跃目录，末尾校验 inode 防 TOCTOU。"""
    first = path.lstat()
    size = first.st_blocks * 512
    if max(first.st_birthtime, first.st_mtime, first.st_ctime) >= cutoff:
        return None
    pending = [path]
    while pending:
        with os.scandir(pending.pop()) as entries:
            for entry in entries:
                st = entry.stat(follow_symlinks=False)
                if (st.st_uid != os.getuid() or st.st_dev != first.st_dev
                        or max(st.st_birthtime, st.st_mtime, st.st_ctime) >= cutoff):
                    return None
                if stat.S_ISDIR(st.st_mode):
                    pending.append(entry.path)
                elif stat.S_ISREG(st.st_mode) and st.st_atime >= cutoff:
                    return None
                size += 512 * st.st_blocks
    last = path.lstat()
    return size if (last.st_ino, last.st_mtime_ns) == (first.st_ino, first.st_mtime_ns) else None

def is_safe_to_remove_worktree(base_dir: Path, wt_dir: Path, merged_pr_head: str) -> bool:
    # 1. 工作区必须绝对干净（无未提交修改、无未跟踪文件）
    if run(["git", "-C", str(wt_dir), "status", "--porcelain"]).stdout.strip():
        return False
    # 2. 禁止自动清理 detached HEAD
    branch = run(["git", "-C", str(wt_dir), "symbolic-ref", "--short", "-q", "HEAD"]).stdout.strip()
    if not branch or not merged_pr_head:
        return False
    # 3. 核验本地 HEAD 确为远端已合入 PR head 的祖先，确保无未推送本地提交
    local_head = run(["git", "-C", str(wt_dir), "rev-parse", "HEAD"]).stdout.strip()
    if local_head != merged_pr_head:
        if run(["git", "-C", str(base_dir), "cat-file", "-e", f"{merged_pr_head}^{{commit}}"]).returncode != 0:
            run(["git", "-C", str(base_dir), "fetch", "-q", "--depth=50", "origin", merged_pr_head])
        if run(["git", "-C", str(base_dir), "merge-base", "--is-ancestor", local_head, merged_pr_head]).returncode != 0:
            return False
    return True
```

同时，在创建新 worktree 的包装脚本末尾植入了零网络、仅输出到 `stderr` 的轻提醒：只要本地 worktree 总数 `>= 8` 或 `/System/Volumes/Data` 可用空间跌破 **300 GiB**，就立即提示先执行 `worktree-hygiene --preview` 审阅清单再做 `--apply`。首次全量巡检即准确揪出 **22 个**已合入且干净的冗余 worktree，所有脏分支和 detached 目录 100% 受保护。

---

## 二、宿主机交互税：24ms 抢焦点奇案的底层事件链与三层免打断路由

磁盘爆满还能靠监控一眼定位，真正困扰整整一周的是一起极其隐蔽的宿主机交互故障：使用语音输入法在桌面端长句口述任务时，麦克风指示灯明明一直亮着，输入框里的实时下划线文字却会毫无征兆地凝固，停录之后后半段长达 **6.8–9.7 秒**的口述凭空消失；此时直接切换输入法，连前面带下划线的文字也会一并蒸发。

起初怀疑过麦克风驱动、残留的桌面自动化软件光标（清掉了 4 个残留光标后故障依旧），甚至怀疑过输入法存在“三四行缓冲区上限”。直到拉出系统底层 `CoreAudio`、`InputMethodKit`、`WindowServer`、`CoreServicesUIAgent` 与 `syspolicyd` 的微秒级日志做时间轴对齐，真相才彻底浮出水面。

### 1. 微秒级事件链：11ms 的焦点闪断如何击穿 9.7 秒语音流

下述两条均为从真实故障现场提取并脱敏的系统事件时间线：

```text
# 故障现场 A：后台原生测试二进制触发 syspolicyd 评估（11ms 焦点夺取 -> 9.694s 停写）
08:25:54.093      CoreAudio           语音输入法启动麦克风采集
08:27:03          build-worker        后台编译任务将新生成的原生桥接测试二进制写入磁盘
08:27:05.987555   InputMethodKit      输入法最后一次调用 Setting marked text 更新临时文字
08:27:05.988838   CoreServicesUIAgent 收到显示程序验证进度窗的请求（距上次更新 +1.28 ms）
08:27:06.000037   CoreServicesUIAgent 程序验证进度窗开始上屏
08:27:06.007535   WindowServer        键盘焦点从前台编辑器切换至 CoreServicesUIAgent（+20 ms）
08:27:06.018293   WindowServer        键盘焦点归还前台编辑器（焦点被夺走仅 10.76 ms ≈ 11 ms）
08:27:06.123606   syspolicyd          完成新构建二进制的 ad-hoc 签名评估
08:27:06.305379   InputMethodKit      输入法收到 Deactivate Server 事件
08:27:15.681      CoreAudio           麦克风关闭；最后 9.694 s 无任何 Setting marked text / Inserting text

# 故障现场 B：后台 go test -race -count=3 触发（24ms 焦点夺取 -> 6.825s 停写）
00:36:25.892      CoreAudio           开始录音
00:37:37.561      InputMethodKit      第 521 次更新 marked text
00:37:37.583      CoreServicesUIAgent 显示程序验证进度
00:37:37.585      WindowServer        键盘焦点切给 CoreServicesUIAgent（距上次更新仅 24 ms）
00:37:37.977      syspolicyd          记录评估标识 a.out（Go 链接器对测试二进制复用的 ad-hoc 签名标识）
00:37:37.979      WindowServer        焦点归还
00:37:44.386      CoreAudio           录音结束；最后 6.825 s 全部丢失
```

对照实验彻底钉死了因果链：
- **排除“行数上限”假说**：在 528px 与 712px 两种宽度的隔离编辑器里，通过标准输入法接口连续合成 600 个汉字（分别排成 19 行与 14 行），均能正常更新并完整提交。
- **7/7 样本 100% 重合**：抽取同一时段内 7 段出现停写（停写后仍在录音 2.3s–30.9s）的长录音，每一段最后一次文字更新前后 **0.4 秒**内，`WindowServer` 都精确记录到 `CoreServicesUIAgent` 从前台应用夺走键盘焦点；而未撞上验证窗的对照组连续录音 165.2 秒全程无损提交。
- **叠加放大器**：另一条后台任务重跑 iOS 模拟器测试时，直接传入 `xcodebuild test-without-building -project ... -scheme ...`，迫使 Xcode 每次重新解析 **16 个 Swift Package Manager 清单可执行文件**，在 8 秒（`17:39:38`–`17:39:46`）内连续引发 **8 次**验证窗抢焦点。

底层机理非常清晰：macOS 语音实时上屏依赖 `NSTextInputClient` 的 `setMarkedText(_:selectedRange:replacementRange:)`，未提交的带下划线文本状态绑定在当前活跃的键盘焦点与输入上下文中。只要后台 Agent 刚编译出的未公证二进制（`go test`、`cargo test`、SPM 清单）执行触发 `syspolicyd` → `CoreServicesUIAgent` 弹窗，哪怕只夺走 **11 ms** 焦点，也会把 `Deactivate Server` 砸进输入法状态机，切断后续转写块的写入通道；且由于带下划线文本尚未 `commit`，用户若直接切换输入法就会触发 `unmark/discard`，导致整段丢失。

### 2. 止血机制：零隐私侵入的 Core Audio 收音门禁 + `.xctestrun` 复用

既不能关闭 macOS 程序验证安全机制，也不能牺牲语音实时上屏，正确切口在后台构建启动器层。我们给工作区内的 `go`、`cargo`、`xcodebuild` 入口加了一层轻量门禁：

1. **只读 Core Audio 输入态探测**：通过 `ctypes` 直接调用 `CoreAudio.framework` 的 `AudioObjectGetPropertyData`，枚举进程列表（FourCC `'prs#'`），检查目标输入法进程是否处于麦克风活跃态（`'piri'` 即 `kAudioProcessPropertyIsRunningInput`）并用 `libproc.proc_pidpath` 精确核验可执行路径——完全不申请麦克风录音权限，也不触碰任何音频流或转写内容。一旦检测到正在收音，后台测试原地排队，直到收音连续静默 **2.0 秒**（留足最终上屏提交时间）再放行。
2. **覆盖“编译中途开始说话”的竞态窗口**：对于 `go test -count=...`，门禁自动注入 `-exec=<build-gate> test-exec`，把收音检测精准插在编译结束、临时二进制真正被内核 `execve` 启动前的最后一毫秒。
3. **消除 SPM 16 连击**：对 `xcodebuild test-without-building`，校验目标模拟器、scheme 以及构建产物目录内唯一的 `.xctestrun` 及其 `TestHostPath`/`TestBundlePath` 存在后，自动改写为 `-xctestrun <descriptor>` 直跑，彻底跳过重新打开工程与解析 16 个 Swift 包清单。

```python
# 脱敏核心：通过 CoreAudio 只读属性探测语音输入法是否在收音（零音频读取）
class VoiceInputProbe:
    def __init__(self, target_suffix: bytes):
        self.target_suffix = target_suffix
        ca = ctypes.CDLL("/System/Library/Frameworks/CoreAudio.framework/CoreAudio")
        self.get_data = ca.AudioObjectGetPropertyData
        self.get_size = ca.AudioObjectGetPropertyDataSize
        self.pidpath = ctypes.CDLL("/usr/lib/libproc.dylib").proc_pidpath

    def is_dictating(self) -> bool:
        addr = AudioObjectPropertyAddress(fourcc("prs#"), fourcc("glob"), 0)
        size = ctypes.c_uint32()
        if self.get_size(1, ctypes.byref(addr), 0, None, ctypes.byref(size)) or not size.value:
            return False
        objs = (ctypes.c_uint32 * (size.value // 4))()
        if self.get_data(1, ctypes.byref(addr), 0, None, ctypes.byref(size), objs):
            return False
        for obj in objs:
            if not self._read_u32(obj, "piri"):  # kAudioProcessPropertyIsRunningInput
                continue
            pid = self._read_u32(obj, "ppid")
            buf = ctypes.create_string_buffer(4096)
            if pid and self.pidpath(pid, buf, len(buf)) > 0 and buf.value.endswith(self.target_suffix):
                return True
        return False

def wait_until_quiet(probe: VoiceInputProbe, settle_sec: float = 2.0) -> None:
    began = quiet_since = None
    while True:
        now = time.monotonic()
        if probe.is_dictating():
            began = began or now
            quiet_since = None
        elif began is None:
            return
        elif quiet_since is None:
            quiet_since = now
        elif now - quiet_since >= settle_sec:
            return
        time.sleep(0.18)
```

实测改造后，两轮完整 iOS 模拟器复测（每次 23 个测试套件、336 项用例）的 Swift 包清单验证从 **16 次降至 0 次**，验证窗抢焦点事件归零；模拟“收音中 → 短暂停顿 → 结束”状态机测试在停录后约 `2.1s` 精确放行且完整透传参数与退出码。

### 3. 三层端侧免打断路由：解决网页上传审批卡死

另一类高频宿主机打断来自无人值守浏览器任务：隔离沙盒浏览器虽然快、不抢键鼠焦点，但一旦流程涉及本地文件上传（`setInputFiles` / `fileChooser`）或触发 `blob:` / `data:` 下载，即便处于全自动模式也会强制弹出人工审批框，导致夜间无人值守任务无限期挂死。为此我们把全部网页与桌面操作收口为三层路由表：

| 路由层级 | 适用场景 | 执行通道 | 焦点占用 | 审批卡死风险 | 保护边界 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Layer A · 隔离沙盒层** | 纯浏览、表单填写、JS 渲染巡检、视觉截图 | 内置隔离 WebView 浏览器 | **零抢占** | 无（严禁走上传/下载） | 与宿主会话完全隔离 |
| **Layer B · 协议直连层** | 涉及文件上传、`blob:`/`data:` 下载、已登录后台操作 | 优先官方 CLI / REST API；必须走网页时通过 DevTools Protocol（`--autoConnect`）直连本机已登录浏览器调协议级 `upload_file` | **零抢占** | **零审批卡死** | 登录、2FA、支付与验证码仍交人工处理 |
| **Layer C · 原生门禁层** | 必须操作原生桌面窗口、系统弹窗或本地构建测试 | 零外部依赖原生系统框架 + Core Audio 收音感知门禁 | 受控排期避让 | 无 | 检测到麦克风收音时自动排队延迟 `>= 2.0s` |

---

## 三、端侧验证层：111 组双端截图门禁与 41 台模拟器手术式瘦身

面对 32+ 台克隆模拟器吃掉 ~98 GiB、单台冷启占用 8.81 GiB 内存的窘境，最容易走的弯路是“砍掉端到端模拟器测试、退回单元测试”。但这道防线恰恰不能撤：移动端大量致命体验缺陷——深色模式下文字与背景撞色、无障碍最大字号撑爆按钮布局、软键盘弹起遮死发送栏、长草稿往返全屏编辑器丢字——静态代码审查和逻辑单测全部失明。

在一次双端正式视觉回归中，完整门禁实打实跑完了 **37 个核心页面 × 3 种显示模式（浅色 / 深色 / 无障碍最大字号）= 111 组双端原生模拟器截图对照**，叠加 17 组原生交互流程（包括系统键盘弹出后发送/收起按钮完整可点击校验、538 字草稿往返全屏编辑器零丢失校验）和 20 项 Web 端校验。端到端验证必须保留，减法只能动在模拟器的运行时冗余上。

### 1. `simslim` 底层原理与 163 项服务裁剪解剖

iOS Simulator 每次冷启动都会拉起一棵庞大的 `launchd` 服务树，默认携带大量面向真实消费设备的常驻进程：锁屏墙纸渲染、Siri 语音与端侧 ML 模型管理、iCloud 账号同步、HealthKit / HomeKit、Wallet、广告诊断遥测等。对于 UI 导航、布局截图和核心网络测试，这些守护进程除了空烧内存和抢占后台 CPU 队列外毫无价值。

借助 `simslim` 对模拟器实施手术式裁剪的关键在于**安全边界与可逆性**：它从不篡改系统共享的 iOS Runtime 镜像，而是向单个模拟器设备写入持久化 `launchd` 禁用覆写项（`simslim off` 可随时完整还原为原厂状态），并把非核心后台服务细分为 **16 大类、173 项守护进程**，同时内置强制豁免的 `alwaysEnabled` 列表以规避已知系统坑：

- `com.apple.assistantd`：**严禁禁用**（宿主托管听写服务；停用会导致系统 Spotlight 进程持续内存泄漏）；
- `com.apple.gamed`：**严禁禁用**（XCUITest 拉起应用依赖 DTServiceHub / GameKit，禁用会造成启动严重超时）；
- `com.apple.sharingd`：**严禁禁用**（系统分享面板必需）；
- **项目级实测保活项**：UI 验收 profile 中额外保留 `photos` 分类（避免 `simctl addmedia` 与跨进程照片选择器超时）、`com.apple.linkd`（支撑 App Intent 按钮回调）与 `com.apple.apsd`（保留推送令牌路径）。实测发现新版系统上 `widgets` 分类关闭后几乎零收益（开启 `2.34 GB / 86 进程` vs 关闭 `2.77 GB / 88 进程`），因此日常开发 profile 保留 `widgets`，而纯应用内截图验收机可进一步裁掉。

| 裁剪分类（摘录代表类目） | 停用守护进程数 | 典型空闲内存估算 | 对应非核心功能 | 对核心 UI 回归影响 |
| :--- | ---: | ---: | :--- | :--- |
| `widgets`（墙纸与组件） | 4 | ~675 MB | `PosterBoard`、`chronod`、`liveactivitiesd` | 纯应用内截图验收可关；锁屏测试按 profile 开启 |
| `siri`（Siri 与端侧智能） | 28 | ~265 MB | `siriinferenced`、`mlruntimed`、`corespeechd` 等 | 无（自动保留 `assistantd` 防泄漏） |
| `other`（杂项后台） | 16 | ~225 MB | Wallet、App Clips、无障碍资源后台下载 | 无 |
| `health`（健康与家居） | 14 | ~135 MB | HealthKit / HomeKit / Fitness 后台 | 仅穿戴配对 profile 开启 |
| `telemetry`（遥测与诊断） | 11 | ~105 MB | DeviceCheck、分析日志、反馈上报 | 无 |
| `icloud`（云同步与账号） | 21 | ~100 MB | iCloud 同步、备份、云钥匙串 | 无 |
| `apps` / `store` / `pim` / `connectivity` / `web` / `family` / `messaging` / `search` / `mdm` | 69 | ~550 MB | 天气、地图、商店、邮件日历、AirDrop、屏幕使用时间等 | 按场景分级 profile 按需开启 |

### 2. 41 台模拟器批量瘦身实测数据与固定双槽位闭环

我们对工作站上存量 **42 台模拟器**做了分级治理：对 **41 台**实施瘦身（其中 18 台纯界面验收机各精准停用 **163 项**后台服务，常规开发机按需保留照片、推送与实时活动，穿戴配对机额外保留连接与健康服务），并专门留出 **1 台完全不动的原厂纯净对照机**，遇到诡异系统级崩溃时直接拿它做 AB 复现，彻底杜绝“怀疑是瘦身把系统改坏”的归因内耗。

在同一台 iPhone 模拟器上执行冷启动并静置 30 秒，三次采样的中位数对比如下：

| 实测指标（同设备冷启 + 30s，三次中位数） | 瘦身前（原厂默认全开） | 瘦身后（界面验收精简态，停用 163 项） | 降幅 / 收益 |
| :--- | ---: | ---: | :--- |
| **常驻运行进程数** | `215` 个 | **`84` 个** | **`-61%`** |
| **内存占用** | `8.81 GiB` | **`2.85 GiB`** | **`-68%`** |
| **一次性克隆磁盘膨胀** | `32+` 台克隆体，约 `98 GiB` | **固定双槽位常数占用** | **线性膨胀归零** |

与此同时，彻底废除“每提一个 PR 克隆一台新模拟器”的习惯，落地 **固定双槽位（`Sim-Slot-A` / `Sim-Slot-B`）+ `boot → verify/doctor → test → shutdown → erase` 状态机**。入口脚本 `sim-boot.sh` 与 `slim-sim.sh` 内建了三道防御细节：

```bash
# 脱敏核心：固定槽位启动、漂移自检与进程组超时保护
# 1. 绝不重启已开机模拟器（可能正被另一路并发 Agent 占用）
if [ "$STATE" = Booted ] && [ "$RESLIM" = 0 ]; then
  if timed 120 "$SIMSLIM" verify "$UDID" --profile "$PROFILE_FILE" >/dev/null 2>&1; then
    timed 300 "$SIMSLIM" doctor "$UDID" --requires "$REQUIRES" >&2 || true
    finish slim
  fi
  log "$UDID 已处于运行态且与 profile 漂移，按原样复用（避免打断并发任务）"
  finish in-use-not-slim
fi

# 2. 关机槽位冷启瘦身：写入 overrides -> 单次冷启 -> 校验漂移 -> 失败自动回退原厂
slim_and_verify() {
  # 注意：simslim 为 Go 编译产物会忽略 SIGALRM，因此必须用独立进程组 TERM -> 5s -> KILL 控超时
  run_with_pgrp_timeout 1200 "$SIMSLIM" on "$UDID" --profile "$PROFILE_FILE" || return 1
  run_with_pgrp_timeout 300 xcrun simctl bootstatus "$UDID" -b >/dev/null || return 1
  run_with_pgrp_timeout 120 "$SIMSLIM" verify "$UDID" --profile "$PROFILE_FILE"
}

if ! slim_and_verify; then
  run_with_pgrp_timeout 1200 "$SIMSLIM" off "$UDID" --preserve-boot-state
  finish failed-restored-stock
fi

# 3. 验收收尾：双槽位彻底归零，磁盘占用锁定为常数
xcrun simctl shutdown "$UDID" && xcrun simctl erase "$UDID"
```

再加上 `cleanup.py` 里针对历史遗留一次性 `ephemeral-pr-*` 模拟器的 72 小时 TTL 清理规则（严格排除 `Sim-Slot-*` 与标准原厂设备，且只删 `state == "Shutdown"` 且 `lastUsedAt` 与 `device.plist` 均超时 72 小时的死设备），移动端验证从此稳定运行在低内存、常数磁盘的稳态区间。

---

## 四、从物理磁盘到代码与文档：四层防膨胀 GC 全景

把磁盘、交互与模拟器全部理顺后，我们发现高并发 Agent 制造熵增的机制在所有层级完全同构——都是“生成成本趋零、回收机制缺失”。因此沿着 `Simple & Solid` 原则，我们把定期 GC 收束为统一清晰的四层治理架构：

![高并发工作站四层防膨胀 GC 与模拟器瘦身双槽位闭环](/diagrams/workstation-four-layer-gc.svg)

| 治理层级 | 典型失控副产物（熵增源） | 量化红线 / 甜点指标 | 确定性护栏与 GC 机制 | 实测稳态收益 |
| :--- | :--- | :--- | :--- | :--- |
| **Layer 1 · 物理磁盘** | `1,100+` 临时目录（~750 GiB）、Spotlight 索引风暴、TCC 拦截、`22` 个已合入旧 worktree | 数据卷可用空间 **`>= 300 GiB`**；验证区 TTL **`72h`** | 归口 `~/.cache/` + `.metadata_never_index`；`lsof/ps` 活跃句柄保护 + `cold_tree` inode 防竞态 + `is-ancestor` worktree 清理 | 消除索引风暴，磁盘余量长期稳守红线之上 |
| **Layer 2 · 端侧与验证** | `24ms/11ms` 验证窗抢焦点、上传审批卡死、`32+` 克隆模拟器（~98 GiB） | 停用 **`163`** 项服务；收音静默等待 **`>= 2.0s`**；双槽位常数复用 | Core Audio 只读收音门禁 + `.xctestrun` 直跑 + 三层免打断路由 + `41` 台模拟器瘦身（留 `1` 台原厂对照） | 进程 **`215→84 (-61%)`**，内存 **`8.81→2.85 GiB (-68%)`**，桌面零打断 |
| **Layer 3 · 上下文与 Skill** | 长会话塞满窗口导致首字延迟飙升与推理衰减；说明文档堆砌口号；长期未触发的“死 Skill”污染工具路由 | 长程上下文甜点 **`~352k`**；Skill 仅保留契约式触发条件 | 接近 352k 甜点主动换代/摘要压缩；指令与 Skill 严禁写入非功能性自夸废话；按调用日志定期清理死 Skill | 远离上下文截断崖，工具路由与召回信噪比显著提升 |
| **Layer 4 · 代码与文档** | Agent 偏爱叠加数百行防御脚手架与兼容层；藏着“只验退出码为 0”的假绿测试与冗余 CI controller；正式文档堆满过程流水账 | 文档体积精简 **`-54%`**；断言必须验证语义输出与负向反例 | 定期减法治理：拆除冗余 CI controller 与吞错降级脚手架；过程草稿隔离在临时 scratch 区，正式文档只留架构真相与最终决策 | 审阅税锐减，彻底根除“套件全绿、实跑返回 0 行”的假绿盲区 |

### Layer 3 与 Layer 4 的两条实操纪律

1. **上下文预算与 Skill 面瘦身（Layer 3）**：模型标称的极限窗口不等于工程最优工作区。实测长程上下文控制在 **352k** 附近处于精度与延迟甜点——继续硬塞历史日志会拉长首字延迟并稀释早期约束。全局规则与 Skill 文件作为常驻前缀注入每一轮推理，须清空非功能性宣传废话，只留触发边界、输入输出 Schema 与失败退出条件，并定期淘汰零触发的死 Skill。
2. **拆掉藏假绿的脚手架与文档瘦身（Layer 4）**：编码 Agent 修错时偏好叠床架屋——包 fallback、套冗余 CI controller、吞错返回空集换取退出码 `0`，直接制造“套件全绿、实跑返回 0 行”的结构性假绿。通过定期减法治理拆除冗余 CI controller 与无用适配层，并把混杂试错过程的说明砍掉 **54%** 冗余篇幅，只留架构不变量与契约，仓库与文档才不会在高频迭代中板结。

---

## 结语

高并发 Agent 会把每一处微小泄漏乘以并发度放大成系统级拖累。把 GC 沉降为自带白名单、活跃句柄感知与 `dry-run` 预览的确定性代码，守住 `Simple & Solid` 的减法纪律，主力工作站才能在每天上亿 token 的冲刷下持续轻盈、安静且可预测。
