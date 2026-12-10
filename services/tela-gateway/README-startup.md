# Tela 完整 Python 启动入口

推荐直接执行：

```text
python3 /root/tela-stage/work/start-tela-web.py
```

需要重启本网关以应用文件更新时：

```text
python3 /root/tela-stage/work/start-tela-web.py --restart
```

所有实际服务管理逻辑均由 Python 标准库实现。两个 .sh 文件仅为旧入口兼容包装，转交同一个 Python 入口。

启动包含：
- 8188 网页和原生 API 转发网关；
- 127.0.0.1:8765 的 Tela 原生 API；
- 请求参数及参考文件私有归档；
- 防重复启动的进程锁、PID 核对、异常退出监测和重试退避；
- 同时检查网页、原生 API 和模型 ready 状态。

不会停止未知服务或强制结束生成中的任务。重启网关前会检查原生生成任务和旧 CLI 生成进程；有任务时提示等待。已有原生 API 会复用，网关重启不会主动重载模型。

环境变量：
TELA_BIN：Tela CLI 路径（要求 0.5.18+，默认优先查找已安装的 0.5.18）。
TELA_INT8_MODEL：H3 INT8 checkpoint 路径。
TELA_HOST：默认 0.0.0.0。
TELA_PORT：默认 8188。
TELA_NATIVE_STEPS：原生 API 默认步数，默认 8。
TELA_JOB_DIR：旧导演台任务目录，默认同目录 jobs。
TELA_AUDIT_DIR：请求私有归档目录；按 request_audit.py 配置，默认同目录 request-audit。

日志：
tela_web.log：网关及监测逻辑异常。
tela-native.log：原生 API、模型加载和监测器记录。
request-audit/<收件编号>/receipt.json：实际收到的参数与参考文件描述；同目录保留上传文件。

源码测试不调用 GPU，可在本目录使用 Python unittest 运行。
脚本本身不创建云平台实例、不配置系统开机服务；云平台若需要自定义启动命令，应指定上面的 Python 入口。
