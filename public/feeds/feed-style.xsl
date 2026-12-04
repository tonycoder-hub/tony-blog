<?xml version="1.0" encoding="utf-8"?>
<xsl:stylesheet version="1.0" xmlns:xsl="http://www.w3.org/1999/XSL/Transform" xmlns:atom="http://www.w3.org/2005/Atom">
  <xsl:output method="html" version="1.0" encoding="UTF-8" indent="yes"/>
  <xsl:template match="/">
    <html xmlns="http://www.w3.org/1999/xhtml" lang="en">
      <head>
        <title><xsl:value-of select="/rss/channel/title | /atom:feed/atom:title"/> Web Feed</title>
        <meta http-equiv="Content-Type" content="text/html; charset=utf-8"/>
        <meta name="viewport" content="width=device-width, initial-scale=1"/>
        <style type="text/css">
          *{box-sizing:border-box}body{margin:0;background:#FAF8F5;color:#1C1B19;font:16px/1.65 ui-sans-serif,system-ui,sans-serif;word-wrap:break-word}
          .wrap{max-width:768px;margin:0 auto;padding:16px 24px 32px}.item{padding-bottom:28px}
          h1,h2{margin:24px 0 16px;padding-bottom:.3em;font-weight:600;line-height:1.3;border-bottom:1px solid rgba(28,27,25,.1)}
          h1{font-size:2em;border:0;margin-top:8px}h2{font-size:1.5em}h3{font-size:1.25em;margin:0 0 4px;line-height:1.3}
          p{margin:0 0 16px}small{font-size:90%;color:rgba(28,27,25,.65)}a{color:#A83E2F;text-decoration:none}a:hover{text-decoration:underline}
        </style>
      </head>
      <body>
        <div class="wrap">
          <p><strong>This is a web feed</strong> (RSS / Atom). <strong>Subscribe</strong> by copying the URL from the address bar into your newsreader.</p>
          <header>
            <h1>
              <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" style="vertical-align:text-bottom;width:1.15em;height:1.15em;margin-right:6px"><rect width="256" height="256" rx="55" fill="#E3702D"/><circle cx="68" cy="189" r="24" fill="#FFF"/><path d="M160 213h-34a82 82 0 0 0-82-82V97a116 116 0 0 1 116 116zm24 0A140 140 0 0 0 44 73V38a175 175 0 0 1 175 175z" fill="#FFF"/></svg>
              Web Feed Preview
            </h1>
            <h2><xsl:value-of select="/rss/channel/title | /atom:feed/atom:title"/></h2>
            <p><xsl:value-of select="/rss/channel/description | /atom:feed/atom:subtitle"/></p>
            <a target="_blank"><xsl:attribute name="href"><xsl:value-of select="/rss/channel/link | /atom:feed/atom:link[@rel='alternate']/@href"/></xsl:attribute>Visit Website &#x2192;</a>
          </header>
          <h2>Recent Items</h2>
          <xsl:for-each select="/rss/channel/item | /atom:feed/atom:entry">
            <div class="item">
              <h3><a target="_blank"><xsl:attribute name="href"><xsl:value-of select="link | atom:link/@href"/></xsl:attribute><xsl:value-of select="title | atom:title"/></a></h3>
              <small>Published: <xsl:value-of select="substring(pubDate, 1, 16)"/><xsl:value-of select="substring(atom:published, 1, 10)"/></small>
            </div>
          </xsl:for-each>
        </div>
      </body>
    </html>
  </xsl:template>
</xsl:stylesheet>
