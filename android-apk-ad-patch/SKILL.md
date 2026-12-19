---
name: android-apk-ad-patch
description: Patch a re-signed Android APK to remove splash ads and bypass native signature-tamper self-exit. Use when the user asks to strip launch or splash ads from an APK, or when a re-signed APK dies with no crash record.
---

# Android APK 开屏广告补丁

面向"重签名后要能正常用"的 APK 改造：去掉开屏/启动广告，同时解决重签名触发的 native 反篡改自杀。

核心判断：**先分清是 dex 层广告逻辑，还是 native 层反篡改**。两者混在一起改，会反复推翻重来。

## 阶段 0：先定性

1. 问清楚现象，二选一：
   - 有崩溃弹窗/崩溃记录 → Java 层异常，走阶段 3 即可。
   - **无任何崩溃记录、进程直接消失** → 反篡改 `exit(0)`，必须先做阶段 4，否则改多少 dex 都会被杀。
2. 用 `adb shell dumpsys package <pkg> | grep signatures` 确认装的是不是自己的重签包。
3. 复现一次并抓日志：`adb logcat -b crash -d`。出现 `exited cleanly (0)`、`FORTIFY: pthread_mutex_lock called on a destroyed mutex`、`libc` 帧，基本就是自杀逻辑。

## 阶段 1：准备工具

固定版本，避免踩 404（`smali` 的 3.0.9 资产名不存在，要用 3.0.10）：

```powershell
$t="C:\Users\<user>\tools\android-re"; New-Item -ItemType Directory -Force $t
Invoke-WebRequest "https://github.com/iBotPeaches/Apktool/releases/download/v2.11.1/apktool_2.11.1.jar" -OutFile "$t\apktool.jar"
Invoke-WebRequest "https://github.com/baksmali/smali/releases/download/3.0.10/baksmali-3.0.10-fat.jar" -OutFile "$t\baksmali.jar"
Invoke-WebRequest "https://github.com/baksmali/smali/releases/download/3.0.10/smali-3.0.10-fat.jar" -OutFile "$t\smali.jar"
Invoke-WebRequest "https://github.com/patrickfav/uber-apk-signer/releases/download/v1.3.0/uber-apk-signer-1.3.0.jar" -OutFile "$t\uber-apk-signer.jar"
python -m pip install capstone --quiet
```

需要真机验证时装 platform-tools：`https://dl.google.com/android/repository/platform-tools-latest-windows.zip`。

## 阶段 2：结构侦察（不改文件）

```python
import zipfile, collections
z = zipfile.ZipFile(apk)
print(dict(collections.Counter(n.split('/')[1] for n in z.namelist() if n.startswith('lib/') and n.count('/')>=2)))
print(dict(collections.Counter(i.compress_type for i in z.infolist())))   # 0=STORED 8=DEFLATE
```

要点：
- ABI 决定能否装、是不是 64 位包；`.so` 若是 STORED，重打包后必须 zipalign 到 4096。
- dex 全部解出来，用 ASCII 直读做关键词扫描，比全量反编译快几个数量级：
  `splash_ad`、`SplashAd`、`HotSplash`、`openScreen`、`SplashOrderSelect` 等。

## 阶段 3：dex 补丁（只动命中的 dex）

1. 只对命中的 dex 反汇编，不要 `apktool d` 全量（大包会被拖到几十分钟）：
   `java -jar baksmali.jar d classesN.dex -o smaliN`
2. 找**唯一收敛点**：广告订单的获取方法。优先选"返回 nullable 订单"的 getter，其次选"订单选择"方法。
3. 改法是在方法体最前面短路，保留原代码（死代码无害），改动最小、最易回滚：

```smali
    const/4 v0, 0x0

    return-object v0
```

4. **改前必须验证空值契约**，否则会引入 NPE：
   - 方法有 `@Nullable` 注解；
   - 所有调用点都有 `if-eqz` 判空；
   - 下游构造器/数据类没有 `Intrinsics.checkNotNullParameter`（smali 里搜 `checkNotNullParameter`）；
   - 最好能找到原代码"本来就返回 null"的分支，证明 null 是合法状态。
5. 汇编回去并核对：`java -jar smali.jar a smaliN -o classesN.dex`，class 数必须与原 dex 一致。

## 阶段 4：native 反篡改（关键）

现象：进程消失、无崩溃记录、`exited cleanly (0)`。

1. 从日志里拿栈帧：`#02 pc 0000000000008f1c /data/app/.../lib/arm64/libXXX.so`。共享库首个 LOAD 段偏移≈文件偏移，可直接用于静态定位。
2. 从 APK 抽出该 `.so`，用 capstone 反汇编故障点附近 0x100 字节。
3. 识别自杀序列（典型）：

```
mov w0, wzr        ; 参数 0
bl  #0x8340        ; exit@plt
```
   前面常伴随若干校验调用 + `sleep(随机 5~14s)`（所以"打开几秒后才消失"）。

4. **不要 nop 掉 `bl exit`**：exit 是 noreturn，编译器会把下一个函数紧接在后面，落下去就是执行垃圾代码。
5. 正确做法：找同一函数内的出口 `ldp x29, x30, [sp, #N]; add sp, sp, #N; ret`，把 kill 块首指令改成跳转到该出口：

```python
import struct
off, target = 0x8ee0, 0x8ed4                  # kill 块首、函数出口
imm = (target - off) // 4
struct.pack_into('<I', data, off, 0x14000000 | (imm & 0x3FFFFFF))
```
6. 改完用 capstone 复检反汇编，确认 `b #<出口>` 落在 `ret` 之前。
7. 一次只改一个自杀点，装到真机验证；还有第二个点会以同样方式暴露。

## 阶段 5：重打包

用 `scripts/repack_apk.py`，它按原条目顺序、原压缩方式、原属性重写 zip，只替换目标条目：

```powershell
python scripts\repack_apk.py --src in.apk --out unsigned.apk --replace classes29.dex=D:\w\classes29.dex --replace lib/arm64-v8a/libbili.so=D:\w\libbili.so
```

不要用 `ZipArchive` Update 模式或随手 `Expand-Archive` 再压：会破坏 `resources.arsc` 的 STORED 属性与对齐。

## 阶段 6：签名

```powershell
java -jar uber-apk-signer.jar -a unsigned.apk -o out --allowResign
```
它会 zipalign + 打 v1/v2/v3 并自校验。产物名形如 `*-aligned-debugSigned.apk`。

若装了 REA，可用它复核签名结构（无需 jadx）：
`rea inspect-apk-signature <apk> --json`，看 `self_consistent`、`digest_matches`。

## 阶段 7：真机验证（别跳过）

```powershell
adb install -r <apk>
adb logcat -c
adb shell am start -n <pkg>/.<MainActivity>
adb logcat -b crash -d
```

坑：
- **锁屏状态下 `am start` 不会拉起进程**，日志是 `ignore resume ... due to black list`。先解锁。
- ROM 常常不记录第三方崩溃，只有 logcat 有料。要连续捕获用后台 `logcat -v time` 落盘，别用 `-d`（缓冲区会滚掉）。
- 首次启动慢是 dex2oat，不要误判为卡死。

## 阶段 8：验收与已知坑

- **开屏广告有频控**（常见 10~30 分钟）：短时间内连开不弹属正常，"5 次弹 1 次"不等于补丁漏了。验证必须"间隔 30 分钟以上的冷启动"，至少 2~3 轮。
- 一个大 App 常有多条开屏渲染链路：订单选择、品牌开屏、实时视频素材、第三方广告 SDK。掐掉订单并不等于全灭。
- 判断偶发广告属于哪条链路：看素材类型（静态图/视频）、有无"跳过"倒计时、有无"广告"角标，再决定打哪条；条件允许时抓当前前台 Activity 名最准。
- 只重签名（不改代码）的对照包是必需的对照实验：对照包也崩 → 反篡改；对照包正常 → 是补丁的问题。

细节与实战案例见 `references/native-tamper.md`、`references/case-bilibili.md`。
自杀点定位脚本见 `scripts/find_kill_sequence.py`。
