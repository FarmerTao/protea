# H7 verification and execution

环境不重建，使用 ENVIRONMENT.md；科学方案见 PROTOCOL.md。不得执行H5/H6或旧launcher。

以下为只读环境/真实工程见证验证；reviewer只执行这些命令，不启动科学实验：

```sh
ssh zkln-05 'cd /data/tyy/protea-agent-bias-20261005/runtime && PYTHONPATH=/data/tyy/protea-agent-bias-20261005/runtime:/home/zkln/.opendde_harness/protea/antibody-panel-20261004/science-deps:/data/tyy/dev/release/OpenDDE-Harness /data/tyy/protea-diffusion-loop-20261003/local-memory-runtime/laya-venv/bin/python -m unittest benchmarks.agent_bias_v1.test_bias benchmarks.agent_bias_v1.test_lifecycle'
ssh zkln-05 'cd /data/tyy/protea-agent-bias-20261005/runtime && /data/tyy/protea-diffusion-loop-20261003/local-memory-runtime/laya-venv/bin/python -m benchmarks.agent_bias_v1.preflight /data/tyy/protea-agent-bias-20261005/engineering/a4'
```

仅owner在最终preflight通过、source冻结、cohort登记之后可调用一次 `python -m benchmarks.agent_bias_v1.schedule`。已存在launch.claim时必须检查原scheduler-handle、queue-events、各身份handles与run-status，不可删claim或重跑。
`run.py`只经GPU租约guard调用；smoke与science注册模式不可混用。guard失败未分配run时队列blocked，应分析原因而非无限重试。PID/资源检查不是科学结果。
