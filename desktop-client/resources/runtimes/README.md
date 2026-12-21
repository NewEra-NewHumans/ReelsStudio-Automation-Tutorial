# 随包内置运行时（macOS whisper-cli）

whisper.cpp 官方 Release 没有 macOS whisper-cli 二进制（只有 XCFramework 静态库）。
Maria 已拍板补齐再发 v0.2.0：发版 CI（仓库根 `.github/workflows/release.yml` 的 macOS 构建）
从 whisper.cpp 官方 v1.9.2 源码（tag `v1.9.2`，commit
`306c88f4d1286aec1bf96e544632897886af5501`，https://github.com/ggml-org/whisper.cpp）
分别构建 arm64 / x64 的 `whisper-cli`，放到本目录后由 electron-builder 以
`extraResources` 打进 Mac 安装包/免安装包：

```
resources/runtimes/
  whisper-cli/
    arm64/whisper-cli
    x64/whisper-cli
    LICENSE-whisper.cpp.txt   （MIT 许可，CI 从官方源码复制）
    SOURCE.txt                （版本/commit/构建参数/二进制 SHA256，CI 生成）
```

- 不用第三方预编译包冒充官方；构建参数与校验见 release.yml 的
  “Build bundled whisper-cli for macOS” 步骤。
- 应用运行时检测优先用内置 whisper-cli（模型管理页显示「已随包内置」），
  离线可直接用；Whisper 模型文件仍需在模型管理页下载一次或离线导入。
- Windows 不走这里：whisper-cli 用官方 Windows 包在模型管理页一键下载安装。
- 本目录在仓库里只有本说明；构建产物不入库（.gitignore 已排除 whisper-cli/）。
