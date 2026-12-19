# native 反篡改定位与修复

## 识别

重签名包"能装、能开、几秒后消失"，且：

- `adb logcat -b crash -d` 里没有 `FATAL EXCEPTION`
- 有 `Zygote: Process <pid> exited cleanly (0)`
- 有 `libc: FORTIFY: pthread_mutex_lock called on a destroyed mutex`（其他线程被强行拆栈的副产物）
- 栈里出现应用自有 `.so`（如 `libbili.so`）+ `bionic/libc.so (exit+24)`

`exited cleanly (0)` 是决定性证据：进程是主动 `exit(0)`，所以系统不记录崩溃。

## 定位

1. 日志里的 `pc` 是相对加载基址的偏移：

```
#02 pc 0000000000008f1c  /data/app/.../lib/arm64/libbili.so
```

共享库首个 LOAD 段的 vaddr 通常为 0，因此该 pc 可直接当文件偏移用。

2. 抽 `.so` 后反汇编该偏移附近（capstone，ARM64）：

```python
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
data = open("libbili.so", "rb").read()
md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
for i in md.disasm(data[0x8ea0:0x8f40], 0x8ea0):
    print("%#08x: %-8s %s" % (i.address, i.mnemonic, i.op_str))
```

典型自杀序列：

```
0x8ee0: mov  x0, xzr
0x8ee4: bl   0x8140        ; 校验 A
0x8ee8: bl   0x8100        ; 校验 B
0x8eec: bl   0x8150        ; 校验 C
0x8ef0: ...                ; 求模 10 后 +5
0x8f14: bl   0x7fc0        ; sleep(5~14s)
0x8f18: mov  w0, wzr       ; 参数 0
0x8f1c: bl   0x8340        ; exit(0) 的 PLT 桩
```

PLT 桩长这样（说明确实是外部函数调用）：

```
0x8340: adrp x16, #0xd7000
0x8344: ldr  x17, [x16, #0x750]
0x8348: add  x16, x16, #0x750
0x834c: br   x17
```

随机 sleep 解释了"打开后还能看几秒广告再消失"。

## 修复

**不要 nop 掉 `bl exit`**：`exit` 是 noreturn，编译器会把下一个函数紧挨着排放；调用返回后会继续执行下一个函数的机器码，行为不可预测。

正确做法：把 kill 块首指令改为跳转到本函数既有出口。

```python
import struct
off, target = 0x8ee0, 0x8ed4
imm = (target - off) // 4
struct.pack_into("<I", data, off, 0x14000000 | (imm & 0x3FFFFFF))
```

改前后：

```
0x8ed4: ldp x29, x30, [sp, #0x10]
0x8ed8: add sp, sp, #0x20
0x8edc: ret
0x8ee0: b   0x8ed4          ; 原来 mov x0, xzr
```

要点：

- 出口必须与函数开头的栈帧规模匹配（如 `sub sp, sp, #0x20` ↔ `add sp, sp, #0x20`）。
- 改完用 capstone 复检，确认分支落在 `ret` 而非 `ret` 之后。
- 一次只改一个自杀点；装真机验证后再看是否需要第二处（多做会放大风险）。
- `.so` 大小不变（原地改 4 字节），重打包时直接替换该条目即可。

## 其他常见形态

- 间接调用：`ldr x8, [x9]; blr x8`（函数指针表），栈上只会看到 `blr` 的返回地址，需要往上找到填表处。
- 多 lib 协作：校验可能在 `libkntr.so`/`libdexvmp.so`，执行在 `libbili.so`。按日志里真正调用 `exit` 的那个改。
- 有的实现调用 `_exit`/`abort`/`kill(getpid(), SIGKILL)`；`abort` 会产生 `signal 6`，反而有日志。
