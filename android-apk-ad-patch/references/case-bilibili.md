# 实战案例：哔哩哔哩 9.24.0（tv.danmaku.bili）

包特征：39 个 dex（约 322MB）、`armeabi-v7a`+`x86` 或 `arm64-v8a` 单 ABI 两种分发、`resources.arsc` 为 STORED、`.so` 全部 DEFLATE。

## 广告链路与补丁点

| 层 | 位置 | 补丁 |
| --- | --- | --- |
| 新版开屏（KSplash） | `classes29.dex` → `kntr.srcs.app.splash.core.SplashOrderSelectComponent.b(SplashSource, rbl2)` | 方法首插入 `const/4 v0, 0x0` + `return-object v0` |
| 旧版开屏兜底 | `classes31.dex` → `tv.danmaku.bili.splash.ad.core.SplashManager.a(Z, SplashSource)` | 同上 |
| native 反篡改 | `lib/arm64-v8a/libbili.so` 偏移 `0x8ee0` | 改为 `b 0x8ed4`（跳函数出口） |

空值安全性已验证：
- `wlx1$c` 构造器无 `checkNotNullParameter`；
- reducer 只把订单写进 `jcl2`，其订单字段本来可空；
- 旧链路三个调用点均有 `if-eqz` 判空。

## 观察到的现象与结论

| 现象 | 结论 |
| --- | --- |
| 首启无广告 | dex 补丁生效 |
| 登录时闪退、之后每次启动闪退且无崩溃记录 | `libbili.so` 反篡改 `sleep(5~14s)` 后 `exit(0)` |
| 仅重签名对照包同样闪退 | 证明与 dex 补丁无关，是签名触发 |
| 修 native 后不闪退，5 次里 1 次仍有广告 | 大概率开屏频控（10~30 分钟），需间隔冷启动复验 |
| 偶发广告是视频 | 可能是实时素材/品牌视频开屏，未走订单选择，属于独立渲染链路 |

## 未完成项

- 视频开屏（`SplashRealtimeMaterialComponent` 相关）在本包中被打散进混淆类，没有独立类文件，需运行时定位：抓广告出现时的前台 Activity，或按素材类型与 UI 特征判定是品牌开屏还是广告 SDK 自渲染。
- 加固层还探测 `de.robv.android.xposed.installer`（日志中 `pm_get_installer_package_name: Unknown package`），说明仍有其他检查项。

## 其它可复用线索

- 关键字符串命中分布可用于快速定位：`splash_ad`（classes31 最多）、`SplashOrderSelectComponent`（classes29）、`HotSplashActivity`（classes29/31）、`SplashShellActivity`（classes31）。
- 开屏订单选择入口只有两处调用：`SplashOrderSelectComponent$onAppStart$1`（冷启）与 `SplashOrderSelectComponent$observerHotShowSelect$1$1$order$3`（热启），改静态方法即可同时覆盖。
- 该包锁屏时 `am start` 不拉起进程（`ignore resume ... due to black list`），真机验证必须先解锁。
