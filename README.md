## 背景

大侠立志传中死亡后要看完动画然后点点点很多次再等待才能载入存档，而原本就有 F8 自动载入上一个存档功能，却在战斗时和战斗死亡后禁用。

## 目标

持久启用 F8，任何游戏时间都可快速回档

## 方法

1. 下载 il2cppdumper
2. 找到 `GameManager.CouldQuickLoad()` patch 使其永远返回 true.
3. 找到 `GameManager.QuickLoad()`，在 `HotKeyManager.Update()` 中插入代码检查 F8 状态，如果有按下则调用 `QuickLoad()`

## 其他

本项目用于为他人提供方案思路，不同版本偏移很可能不一致. 

当前 buildid: 21877242

---

以下大部分由 GPT5.5 生成

## 游戏信息

游戏目录：

`/home/myuan/.local/share/Steam/steamapps/common/WulinSH/`

游戏是 Unity IL2CPP Windows x64。

关键文件：

- `GameAssembly.dll`
- `Wulin_Data/il2cpp_data/Metadata/global-metadata.dat`

`ScriptingAssemblies.json` 中有 `Assembly-CSharp.dll`，但代码已被 IL2CPP 编进 `GameAssembly.dll`，不是可直接改托管 DLL 的 Mono 项目。

## IL2CPP 解析

用 Il2CppDumper 解析：

```bash
DOTNET_ROLL_FORWARD=Major dotnet tools/il2cppdumper/net7/Il2CppDumper.dll \
  /home/myuan/.local/share/Steam/steamapps/common/WulinSH/GameAssembly.dll \
  /home/myuan/.local/share/Steam/steamapps/common/WulinSH/Wulin_Data/il2cpp_data/Metadata/global-metadata.dat \
  work/il2cppdump
```

生成物：

- `work/il2cppdump/dump.cs`
- `work/il2cppdump/script.json`
- `work/il2cppdump/il2cpp.h`
- `work/il2cppdump/stringliteral.json`
- `work/il2cppdump/DummyDll/`

关键入口：

- `GameManager.CouldQuickLoad()`：RVA `0x409E20`
- `GameManager.QuickLoad()`：RVA `0x4123A0`
- `SaveManager.LoadLasted()`：RVA `0xD37C40`
- `HotKeyManager.Update()`：RVA `0x2B0FD20`
- 输入 `GetKeyDown(KeyCode)` 包装函数：VA `0x182AF5AF0`
- `HotKeyType.QuickLoad = 37`
- `HotKeyType.QuickSave = 36`
- `KeyCode.F8 = 289`

## 补丁方案

原始 DLL 已备份：

```bash
backups/GameAssembly.dll.original
```

原始 hash：

```text
b1bc55217bbd30682da9370c0a8ffeb7a5c8847618e9b529b42cc001996572d7
```

补丁脚本：

```bash
scripts/patch_gameassembly.py
```

补丁做两件事：

1. 把 `GameManager.CouldQuickLoad()` 函数入口改为直接返回 true。
2. 在 `HotKeyManager.Update()` 入口加静态 hook：每帧先检测 `KeyCode.F8 = 289`，按下时直接调用 `GameManager.QuickLoad()` 并返回；没按 F8 时继续执行原始 `HotKeyManager.Update()`。

这个方案不依赖普通热键列表、战斗热键列表或 `HotKeyEntity.EnvMode`

### CouldQuickLoad

- RVA：`0x409E20`
- PE section `il2cpp`
  - VMA：`0x180349000`
  - file offset：`0x347A00`
- 目标文件偏移：`0x408820`

写入机器码：

```asm
mov al, 1
ret
```

也就是：

```text
B0 01 C3
```

验证反汇编：

```text
0000000180409e20:
   b0 01    mov al,0x1
   c3       ret
```

### HotKeyManager.Update

- `HotKeyManager.Update()` VA：`0x182B0FD20`
- 入口文件偏移：`0x2B0E720`
- hook VA：`0x182B678DC`
- hook 文件偏移：`0x2B662DC`
- 原始入口前 5 字节：`48 89 5C 24 10`
- 修改后：`jmp 0x182B678DC`

hook 放在 `il2cpp` raw section 末尾与 `.rdata` 之间的零填充区，并把 `il2cpp` section virtual size 从 `0x281e8dc` 扩到 `0x281e95c`，不新增 PE section。

hook 逻辑：

```asm
push rcx
sub rsp, 0x20
mov ecx, 0x121        ; UnityEngine.KeyCode.F8
xor edx, edx
call 0x182AF5AF0      ; 输入 GetKeyDown(KeyCode)
test al, al
je continue_original
xor ecx, ecx
call 0x1804123A0      ; GameManager.QuickLoad()
add rsp, 0x20
pop rcx
ret

continue_original:
add rsp, 0x20
pop rcx
mov [rsp+0x10], rbx   ; 被入口 jmp 覆盖的原始指令
jmp 0x182B0FD25
```

## 使用

执行补丁：

```bash
uv run scripts/patch_gameassembly.py patch
```

还原补丁：

```bash
uv run scripts/patch_gameassembly.py restore
```
