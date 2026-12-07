# phone-tunnel-proxy

把手机上 VPN 的联网能力，通过多条 TCP 长连接"搬运"到电脑，变成浏览器、
git 命令行都能直接使用的本地 HTTP 代理。仅依赖 Python 标准库，无第三方包。

## 架构

```
手机(VPN) --多条空闲TCP长连接--> 隧道端口 0.0.0.0:8123（IP白名单 + TOKEN 认证）
                                  |
浏览器(本机) --> 代理端口 127.0.0.1:8888
                    |
                取一条空闲连接，纯字节双向转发（不解析、不修改）
```

- 隧道端口：手机连入，认证后连接进空闲池；空闲期哨兵检测断线
- 代理端口：只绑回环，绝不暴露局域网；浏览器把它当普通 HTTP 代理用

## 快速开始（电脑端）

双击 `启动代理.bat` 即可：已在运行会提示"无需重复启动"，不会端口冲突；
关闭窗口即停止服务。

手动启动：

```powershell
python pc_server.py --token <你的密钥>
```

- 密钥建议用随机字符串，也可以用环境变量 `TUNNEL_TOKEN` 传入
- 手机 IP 由 DHCP 分配时可能变化，用 `--allowed-ip a.b.c.d` 更新白名单（逗号分隔可多个）
- 端口被占用时启动会直接报错并给出 PowerShell 查询命令

## 浏览器配置（推荐 ZeroOmega 扩展）

1. ZeroOmega 新建一个情景模式：**HTTP 代理** `127.0.0.1` 端口 `8888`
2. 需要"选域名走代理、其余直连"时，用 auto switch 情景模式加规则：
   - 条件类型选 **Host 通配符**，注意要写 `*.google.com` 这种带 `*.` 的形式——
     只写 `google.com` 是精确匹配，匹配不到 `www.google.com`
   - 别忘了补一条不带 `*.` 的裸域，覆盖直接访问主域的情况
3. **把 ZeroOmega 的启动情景模式设为 auto switch**——否则浏览器每次重启都停在
   "直接连接"，规则等于没生效（最容易踩的坑）

git 命令行这类程序不读浏览器扩展，配置方法见下一节。

## git 命令行走隧道代理

git 命令行不读浏览器代理设置，需要显式配置。推荐只让 github.com 走隧道，
不影响访问其他代码托管站：

```powershell
git config --global http.https://github.com.proxy http://127.0.0.1:8888
```

- 撤销：`git config --global --unset http.https://github.com.proxy`
- 前提：电脑端服务在跑、手机端在线
- GitHub 官方 CLI（`gh`）不读 git 配置，用环境变量传同一地址：
  `set HTTPS_PROXY=http://127.0.0.1:8888`

## 手机端

见 [docs/phone-setup.md](docs/phone-setup.md)：现成脚本使用步骤、协议对接
规范、参数建议、常见坑。

## 目录结构

```
pc_server.py          电脑端隧道代理服务（核心）
启动代理.bat          电脑端一键启动（双击即用）
phone/                手机端三件套（phone_client.py + tinyproxy.conf + start.sh）
docs/                 手机端配置文档（phone-setup.md）
```

## 自测

本机自测脚本在 `_selftest/`（被 .gitignore 排除，不入库），覆盖 6 项：
认证失败被拒、认证成功、白名单拒绝、HTTP 转发、CONNECT 隧道转发、
空池 5 秒超时。使用临时端口，不影响正式服务。

```powershell
python _selftest/test_all.py
```

## 已知问题与经验

- **手机端连接池太小会打空池**：浏览器开一个页面要并发十几条连接，POOL=4 时
  极易耗尽；代理端口对空池最多等 5 秒就断开，浏览器侧表现为连接被中止。
  手机端建议 POOL=16 起（`phone/` 里的脚本已是 16）。
- **"连接都在但全部超时"** = 手机 TCP 还连着、VPN 出口已断。先在手机上确认
  VPN 正常，再看代理服务。

## 安全

- 代理端口只绑 `127.0.0.1`；隧道端口有 IP 白名单 + TOKEN 认证，部署时务必
  换掉示例/测试密钥
- 日志只记事件（连接数、认证结果），不记录任何流量内容
- 本仓库以私有方式托管；如需转公开，先检查 `pc_server.py` 中 `--allowed-ip`
  的默认值和文档里是否残留内网地址信息
