<div align="center">

# Prometheus-Rust Deobfuscator

**Static deobfuscator and decompiler for Lua/Luau scripts protected by Prometheus-Rust**

[![Tests](https://github.com/biggesttard/prometheus-rust-deobfuscator/actions/workflows/tests.yml/badge.svg)](https://github.com/biggesttard/prometheus-rust-deobfuscator/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/python-3.8%2B-blue?logo=python&logoColor=white)
![No dependencies](https://img.shields.io/badge/dependencies-none-brightgreen)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

[Demo](#demo) · [How It Works](#how-it-works) · [Quick Start](#quick-start) · [CLI Reference](#cli-reference) · [Library](#library) · [Testing](#testing) · [Limitations](#limitations)

</div>

---

A static deobfuscator for Lua protected by [**Prometheus-Rust**](https://github.com/prostone4/Prometheus-Rust), the Rust rewrite of the Prometheus obfuscator. It peels off every source-level layer, identifies the randomised register VM's opcodes, decodes the bytecode, and decompiles it back to structured Lua you can read, edit, and run.

- **Static.** The input is only analysed, never executed.
- **Every preset.** Minify, Weak, Cff, Vmify, Medium and Strong, custom step orders, and a VM nested inside another VM.
- **Readable output.** Real `if`/`while`/`for` structure, method calls, closures, table constructors, and names taken from context.
- **No dependencies.** Plain Python 3.8+.

---

## Demo

**Input:** [`samples/demo.strong.lua`](samples/demo.strong.lua), a small script turned into 221 KB by the Strong preset:

```lua
-- obfuscated by PrometheusRust leakd.fr
local D={"6MUJXgxL=";"6A+7dIoxw21==","6ZFN=";"sgmA_Y&]kE:_W(s#", ...
-- encrypted strings, flattened control flow, anti-tamper, a randomised register VM ...
```

**Running the deobfuscator:**

```
$ python deobf.py samples/demo.strong.lua
  - folded 17773 number expressions
  - unflattened 35 dispatcher loops
  - inlined a constant array (144 entries, 155 uses)
  - decrypted 130 strings
  - removed the anti-tamper block
  - devirtualized 14 functions
wrote output/demo.strong.deobf.lua
```

**Recovered output:** 221 KB down to 3.4 KB ([full file](output/demo.strong.deobf.lua), [original](samples/original/demo.lua)):

```lua
local class1 = {}
class1.__index = class1

function class1.new()
    return setmetatable({first = 1, last = 0, items = {}}, class1)
end

function class1:push(arg1)
    self.last = self.last + 1
    self.items[self.last] = arg1
end

function class1:pop()
    if self.first > self.last then
        return nil, "empty"
    end
    local v3 = self.items[self.first]
    self.items[self.first] = nil
    self.first = self.first + 1
    return v3
end

local v4 = class1.new()
for i = 1, 3 do
    v4:push(i * i)
end
while true do
    local v5, v6 = v4:pop()
    if not v5 then
        print("stop", v6)
        break
    end
    print(v5)
end
```

---

## How It Works

```
┌──────────────────────────────────┐
│  Prometheus-Rust Script          │
└──────────────┬───────────────────┘
               │
               ▼
┌──────────────────────────────────┐
│  1. Parsing                      │ ➔ Lua 5.1 / Luau source to a
│                                  │   scoped syntax tree
└──────────────┬───────────────────┘
               │
               ▼
┌──────────────────────────────────┐
│  2. Source Layers                │ ➔ Numbers, dispatcher loops, constant
│                                  │   array, strings, proxies, anti-tamper
└──────────────┬───────────────────┘
               │
               ▼
┌──────────────────────────────────┐
│  3. Opcode Recovery              │ ➔ Matches each randomised handler
│                                  │   against 64 known templates
└──────────────┬───────────────────┘
               │
               ▼
┌──────────────────────────────────┐
│  4. Bytecode Decoding            │ ➔ Rebuilds prototypes, constants,
│                                  │   captures and line numbers
└──────────────┬───────────────────┘
               │
               ▼
┌──────────────────────────────────┐
│  5. Decompilation                │ ➔ Value flow, locals, expressions,
│                                  │   loops, branches, closures
└──────────────┬───────────────────┘
               │
               ▼
┌──────────────────────────────────┐
│  6. Naming & Printing            │ ➔ Names from context, clean
│                                  │   formatting
└──────────────┬───────────────────┘
               │
               ▼
┌──────────────────────────────────┐
│   Clean Lua / Luau Source        │
└──────────────────────────────────┘
```

Steps 2 to 6 repeat while a VM is left, so a VM inside a VM comes apart too.

### What Each Pass Is Undone To

| Obfuscator step | Result |
|---|---|
| Vmify / Cff | Opcodes identified, bytecode decompiled to loops, ifs, functions and closures |
| Cff on top of a VM | Dispatcher loops put back in order |
| ConstantArray | Entries decoded (base64, base85, mixed), un-rotated and inlined |
| EncryptStrings | Decrypted with the constants found in the file |
| SplitStrings, NumbersToExpressions | Joined and calculated |
| ProxifyLocals, WrapInFunction, AddVararg | Removed |
| AntiTamper, Watermark, WatermarkCheck | Removed |
| Line-number shim | Removed |

---

## Quick Start

```sh
git clone https://github.com/biggesttard/prometheus-rust-deobfuscator
cd prometheus-rust-deobfuscator
python deobf.py samples/demo.strong.lua
```

The result lands in `output/`. Use `-o` to choose another place. Git ignores everything in `output/` except the demo results, so your own files stay local.

---

## CLI Reference

```sh
python deobf.py <input> [options]
```

| Flag | Effect |
|---|---|
| `-o`, `--output <path>` | Write the result here (default: `output/<name>.deobf.<ext>`) |
| `--disasm <path>` | Also write the VM bytecode listing |
| `--no-devirt` | Undo the outer layers only and leave the VM in place |
| `--keep-names` | Keep the names found in the file where possible |
| `-q`, `--quiet` | Only print errors |

---

## Library

```python
from pathlib import Path
from prom_deobf import deobfuscate

text = Path("obfuscated.lua").read_bytes().decode("latin-1")
result = deobfuscate(text)

print(result.source)       # recovered Lua
print(result.steps)        # what was undone, in order
print(result.warnings)     # anything left in place
```

---

## Testing

```sh
python tests/check_samples.py
```

GitHub Actions runs this on pushes to `main` and on pull requests. It also runs the Lua 5.1 results and compares what they print with the original script.

The larger suites obfuscate code themselves, so they need a build of [Prometheus-Rust](https://github.com/prostone4/Prometheus-Rust) and Lua 5.1:

| Command | What it checks |
|---|---|
| `python tests/run.py --obf <exe> --lua <lua>` | Test scripts through every preset and step; original and result must print the same |
| `python tests/run.py --obf <exe> --lua <lua> --fuzz 100` | The same with random programs (`--luau` for Luau syntax) |
| `python tests/corpus.py --obf <exe> --dir <folder>` | Any folder of Lua files; strings, names and functions must all survive |

Results of the last full run:

| Suite | Result |
|---|---|
| Test scripts, every preset and step | 270 of 270 |
| Random programs | 400 of 400 |
| Lua for Windows library and example files | 631 of 634 |
| 4,500-line script on Strong (12 MB obfuscated) | Same output, about 20 seconds |

Two of the other three files are rejected by the obfuscator. In the third, the obfuscator had already folded `#"nil"` to `3`.

---

## Project Layout

```
deobf.py              Command-line interface
prom_deobf/
  lua_ast.py          Lua / Luau parser and syntax tree
  passes.py           Source-level passes (strings, numbers, control flow, anti-tamper)
  templates.py        Handler templates of the VM
  vm.py               VM detection, opcode recovery, bytecode decoding, disassembly
  decompile.py        Bytecode to structured Lua
  printer.py          Naming and pretty printing

samples/              Obfuscated demo scripts, one per preset
samples/original/     The same scripts before obfuscation
output/               Deobfuscated result for each sample
tests/                Sample check, round-trip runner, random program generator
third_party/          License of the code the VM templates come from
.github/workflows/    CI
```

---

## Limitations

- **Local names and comments are gone.** The obfuscator erases them. Names come from context where possible (`local insert = table.insert`, `utils` for `require("utils")`, `self` in methods); otherwise they are numbered, such as `fn3`, `tbl2` or `arg1`.
- **Some syntax has no trace in the bytecode.** `continue` usually comes back as an equivalent `if`, `x += 1` on a plain variable as `x = x + 1`, and `do ... end` blocks disappear.
- **Luau results are checked through the obfuscator's VM in Lua 5.1.** They have not been run in Roblox.
- **Built against one version of Prometheus-Rust.** If a future release changes the VM, unknown handlers are reported as errors or warnings, never guessed.
- **Big files need memory.** A 12 MB input takes about 1 GB.

---

## Credits

Based on Prometheus by Elias Oelschner, https://github.com/prometheus-lua/Prometheus

The VM handler templates in [`templates.py`](prom_deobf/templates.py) come from Prometheus-Rust and are covered by [its license](third_party/PROMETHEUS-RS-LICENSE).

---

## License

MIT. See [LICENSE](LICENSE). The templates credited above keep their own license.
