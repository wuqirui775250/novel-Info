# Tela 分镜连续生成与任务产物

分镜审查页可勾选多个分镜，点击“连续生成所选”，按分镜序号逐个生成并追加候选。旧候选保留；单镜失败会继续后续分镜并汇总失败，取消后不再启动下一镜。

需要画面衔接时，使用各分镜已有的“继承上一镜尾帧”选项。连续生成不强制尾帧继承，也不自动拼接视频。

任务队列新增候选视频预览、下载，以及每次 Tela 请求的参数和参考文件副本。已完成的视频在整批任务结束前即可下载。参数中的 Base64 替换为可读文件描述，保留原文件字节、大小和 SHA-256。

## 原生 API 网关

`services/tela-gateway/` 保存配套 Python 网关与原导演台页面。原生 `tela serve` 应监听 `127.0.0.1:8765`，网关的 `TELA_HOST`、`TELA_PORT` 控制对外监听。`TELA_BIN` 和 `TELA_INT8_MODEL` 指定旧导演台调用的 CLI 与模型路径。

网关将 `/health`、`/v1/videos`、`/v1/models` 及其子路径转发至原生服务。每次原生视频请求均在实例端私有归档，`X-Tela-Request-Id` 响应头返回收件编号。可用 `TELA_AUDIT_DIR` 指定归档目录；默认保存到网关目录的 `request-audit/`，权限为 0700，没有公开浏览接口。认证头不写入归档。旧导演台的 CLI 渲染不经过该原生 API 收件归档。

应用端请求镜像及文件保存在项目 `logs/tela-*` 下，视频下载到项目 `shots/`，任务 checkpoint 保存访问路径。运行数据、请求素材、模型、密码和真实配置不纳入 Git。

## 验证状态

顺序生成、跨章节排序、取消、失败后继续、请求归档、API 下载与收件编号共 6 项测试通过。Linux 生产构建和类型检查通过；隔离镜像使用模拟 Tela 完成了选镜、顺序生成、任务产物下载及请求记录的端到端验证，没有调用真实 GPU。

2026-12-10 已将功能版本 `c14ae21f225823d627a4eff7854859af3a61efeb` 部署为 `novel-info:20261210-tela-c14ae21`。线上页面、健康检查、新接口参数校验、页面脚本资源加载通过；原环境配置及数据挂载保留，项目、分镜、候选视频和任务记录数量与切换前一致。生产环境未额外提交 GPU 生成任务。

```sh
node --test tests/shot-sequence.test.mjs tests/tela.test.mjs tests/tela-audit.test.mjs
```

## 本地构建与远程部署

在有足够内存的 Linux Docker 环境中构建，通过构建参数保留 `/novel` 前缀：

```sh
docker build --build-arg NEXT_PUBLIC_IC_BASE_PATH=/novel \
  --label org.opencontainers.image.revision=<功能提交SHA> \
  -t novel-info:<版本> .
```

构建上下文需要预先准备 `vendor/openclaude/dist/sdk.mjs`（可运行 `node scripts/ensure-agent.mjs`）。镜像导出、上传及校验后，在目标服务器导入，避免在约 2GB 内存的生产机器编译。

`scripts/deploy-built-image.py` 适配本次服务器部署：容器 `novel-info`、host 网络、内部端口 4600、前缀 `/novel`、Nginx 静态目录 `/var/www/infinite-creation-novel/static`。其他部署方式会被预检查拒绝。默认仅预检查；带 `--apply` 才会备份 SQLite 和容器配置、保留原挂载并切换新容器，启动或验收失败时尝试自动回退。备份保存在实例的 root 私有目录中。

```sh
python3 scripts/deploy-built-image.py --image novel-info:<版本> --revision <功能提交SHA>
python3 scripts/deploy-built-image.py --image novel-info:<版本> --revision <功能提交SHA> --apply
```


## 完整 Python 启动入口与重启恢复

GPU 实例请直接运行：

```text
python3 /root/tela-stage/work/start-tela-web.py
```

该入口同时启动并检查 8188 网关、8765 原生 API、模型就绪状态和私有请求归档。重复运行会复用已有服务；网关内的 Python 监测器会在原生 API 异常退出后按退避策略重新启动。两个旧 .sh 入口仅保留兼容包装，不再承载服务管理逻辑。

需要更新网关代码时可加 `--restart`；生成任务正在运行时会拒绝重启，不会强制杀死未知服务，也不会主动重启已就绪的模型进程。云平台的实例启动命令应指向这个 Python 入口，脚本不会自行创建或重启云实例。

完整文件与说明位于 `services/tela-gateway/README-startup.md`。Linux 下可运行 Python unittest 验证启动、重复启动、退避及端口退出扫描；这些测试不调用 GPU。

本次已部署至 GPU 实例，并从 Studio 服务器验证 `/health` 返回 200、`ready=true`，原生视频接口返回正常参数校验和收件编号；未自动重新提交用户失败的分镜。
