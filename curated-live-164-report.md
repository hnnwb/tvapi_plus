# 直播源收集整理报告（基于 channel-list-dedup-2026-11-29）

## 结果概览

- 目标频道：**164 个**（央视/CGTN 40、卫视 38、地方 41、影视 11、体育 7、教育 6、纪实 4、少儿 2、4K 2、其它 13）
- **已验证可解码：82 个** = 72 个来自本项目已发布清单/大陆快照（V）+ 10 个本次新抓且 FFmpeg 有界样本解码成功（P）
- **未验证候选：79 个**（E）：名称精确匹配自 53 个可读上游清单，FFmpeg 有界样本解码未通过或超时，仅作候选
- **无候选：3 个**（N）：CGTNALBY、4K60PHLG-HEVC-EAC3测试、4K60PSDR-H264-AAC测试
- 上游清单抓取：55 个中成功 53 个；失败 `zhuiju-vma-iptv-source`（SSL）、`backup-panda-kr`（HTTP 530）
- 已按项目配置排除 17 个不适合收录的源（过期签名、付费/活动、用户直播间、高失效比等），并过滤疑似 token URL。

## 分级说明

- `V`：来自本项目公网 5,007 条清单或大陆本地快照，均有界样本 FFmpeg 解码成功。
- `P`：本次从上游清单抓取后，本机 FFmpeg 有界样本解码成功（2 秒 / 15 秒上限）。
- `E`：上游清单精确频道名匹配，但本次解码失败或超时；**未验证可用**。
- `N`：53 个上游清单中未找到候选。
- 所有级别都只代表该次有限样本结果，不等于持续直播、客户端兼容、版权或转载授权。

## 无候选频道

- CGTNALBY（央视 / CGTN）
- 4K60PHLG-HEVC-EAC3测试（4K / 测试）
- 4K60PSDR-H264-AAC测试（4K / 测试）

## 本次新解码成功（P）

- CGTNar ← https://arabic-liveali.cgtn.com/hls/LSveq57bErWLinBnxosqjisZ220802LSTefTAS9zc9mpU08y3np9TH220802cd/playlist.m3u8（IPTV-org News Category Playlist）
- CGTNEN ← https://english-livebkali.cgtn.com/live/encgtn_0.m3u8（Aptv 直播源）
- CGTNsp ← https://espanol-liveali.cgtn.com/hls/LSveOGBaBw41Ea7ukkVAUdKQ220802LSTexu6xAuFH8VZNBLE1ZNEa220802cd/playlist.m3u8（IPTV-org News Category Playlist）
- CGTN西班牙语 ← https://espanol-liveali.cgtn.com/hls/LSveOGBaBw41Ea7ukkVAUdKQ220802LSTexu6xAuFH8VZNBLE1ZNEa220802cd/playlist.m3u8（IPTV-org News Category Playlist）
- CGTN阿拉伯语 ← https://arabic-liveali.cgtn.com/hls/LSveq57bErWLinBnxosqjisZ220802LSTefTAS9zc9mpU08y3np9TH220802cd/playlist.m3u8（IPTV-org News Category Playlist）
- 吉林乡村频道 ← http://bobohome.ignorelist.com:20247/migu?id=968553176（易发TV直播）
- 吉林影视频道 ← http://bobohome.ignorelist.com:20247/migu?id=968553184（易发TV直播）
- 吉林生活频道 ← http://bobohome.ignorelist.com:20247/migu?id=968553133（易发TV直播）
- 吉林综艺文化频道 ← http://bobohome.ignorelist.com:20247/migu?id=968553163（易发TV直播）
- 吉林都市频道 ← http://bobohome.ignorelist.com:20247/migu?id=968553190（易发TV直播）
- 嘉佳卡通 ← http://116.237.170.51:7788/614952364（周J 优选线路）
- 经典动画大集合 ← http://116.237.170.51:7788/629942219（周J 优选线路）
- 中华特产 ← http://120.76.248.139/live/bfgd/4200000158.m3u8（suxuang IPv4）
- 环球旅游 ← http://120.76.248.139/live/bfgd/4200000147.m3u8（周J 优选线路）
- 中国教育电视台 ← http://61.138.128.226:29901/tsfile/live/1021_1.m3u8?key=txiptv&playlive=1&authid=0（山东地方台）

## 未验证候选（E，前 30 条）

- CGTN ← https://0472.org/hls/cgtne.m3u8（Aptv 直播源）
- CGTNru ← https://0472.org/hls/cgtne.m3u8（Aptv 直播源）
- CGTN俄语 ← https://0472.org/hls/cgtne.m3u8（Aptv 直播源）
- CGTN外语纪录 ← http://103.236.77.86:29824/609006487（vinkerq iptv-api）
- 发现之旅 ← http://137.175.111.185/bfgd/?id=151（小马直播）
- 老故事 ← http://137.175.111.185/bfgd/?id=166（小马直播）
- 中国农林卫视 ← http://103.236.77.86:29824/956904896（vinkerq iptv-api）
- 国学频道 ← http://137.175.111.185/bfgd/?id=169（小马直播）
- 上海第一财经 ← http://t.061899.xyz/tl/tl.php?id=dycj（suxuang IPv4）
- 上视东方影视 ← http://103.236.77.86:29824/617290047（vinkerq iptv-api）
- 上视新闻综合 ← http://bobohome.ignorelist.com:20247/migu?id=651632657（易发TV直播）
- 优漫卡通频道 ← http://103.236.77.86:29824/626064703（vinkerq iptv-api）
- 体育休闲频道 ← http://103.236.77.86:29824/626064707（vinkerq iptv-api）
- 公共新闻频道 ← http://103.236.77.86:29824/626064693（vinkerq iptv-api）
- 南京十八频道 ← http://103.236.77.86:29824/838151753（vinkerq iptv-api）
- 南京教科频道 ← http://103.236.77.86:29824/838153729（vinkerq iptv-api）
- 南京新闻综合频道 ← http://103.236.77.86:29824/838109047（vinkerq iptv-api）
- 南通新闻综合 ← http://ott.mobaibox.com/PLTV/3/224/3221228462/index.m3u8（周J 移动线路）
- 宜兴新闻综合 ← http://103.236.77.86:29824/955227996（vinkerq iptv-api）
- 宿迁新闻综合 ← http://103.236.77.86:29824/639731832（vinkerq iptv-api）
- 广东珠江频道 ← http://103.236.77.86:29824/639731952（vinkerq iptv-api）
- 江苏国际 ← http://103.236.77.86:29824/626064674（vinkerq iptv-api）
- 江苏城市频道 ← http://103.236.77.86:29824/626064714（vinkerq iptv-api）
- 江苏影视频道 ← http://103.236.77.86:29824/626064697（vinkerq iptv-api）
- 江苏教育 ← http://ott.mobaibox.com/PLTV/3/224/3221228613/index.m3u8（周J 移动线路）
- 江苏综艺频道 ← http://103.236.77.86:29824/626065193（vinkerq iptv-api）
- 泰州新闻综合 ← http://ott.mobaibox.com/PLTV/3/224/3221228209/index.m3u8（周J 移动线路）
- 海南广播电视总台少儿频道 ← http://103.236.77.86:29824/962067523（vinkerq iptv-api）
- 海南广播电视总台文旅频道 ← http://103.236.77.86:29824/962067526（vinkerq iptv-api）
- 海南广播电视总台新闻频道 ← http://103.236.77.86:29824/962067517（vinkerq iptv-api）

## 产物

- `curated-live-164.txt`：TVBox `#genre#` 格式，按原表 10 个分组，每频道 1 主地址 + 最多 2 备选。
- `curated-live-164.m3u`：同名 M3U，仅主地址。
- 生成时间：2026-11-29；源数据来自公开清单，不含凭据。
