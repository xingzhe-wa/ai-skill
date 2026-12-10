# 工程画像：hdmap_service（2026-09-17）

| 项 | 内容 | 证据 |
|---|---|---|
| 构建入口 | `bash scripts/build_scene_image.sh --scenes <scene> --tag <tag> --build-type prod`（`make build-scene` 同）；内部 `mktemp -d` 建临时上下文，只拷 `src/ scripts/ Dockerfile pyproject.toml uv.lock docker/ data/conf/service.yaml data/conf/hdmap_lib/{.gitkeep,hdmap_lib.conf,<conf_dir>/} data/map/<map_dir>/` | `scripts/build_scene_image.sh:220-280,282-353` |
| 不用的入口 | `scripts/build_scene_images.py` 依赖 CI 产物 `.docker-build/release`，本地不可用；`docker/build/*.dockerfile`、`docker/README.md` 为旧流程 | `build_scene_images.py:196-201` |
| 镜像命名 | `hdmap/hdmap-ecs:<tag><-场景短名><-dev>`；`port_tuas` 短名 `tuas`；`--tag dev` → `dev-tuas` | `build_scene_image.sh:57-68,190-217,290-297` |
| 烧进镜像 | `builder` 阶段 `COPY data/conf/ data/map/ src/`；最终镜像 `/app/data/conf`、`/app/data/map`；**conf 与 map 都烧死，无默认 volume** | `Dockerfile:149-199,279-280,384` |
| 可挂载覆盖 | 仅 `HDMAP_BAKE_MAP_ASSETS=false` 可让 map 目录为空再挂载；conf 永远烧入 | `Dockerfile:20-23,219-230` |
| 运行时数据路径 | `/app/data/conf/hdmap_lib/<conf_dir>/scene_element.json`；`/app/data/map/<map_dir>/map.bin`；场景表在 `data/conf/service.yaml::map_scenes.scenes.*.{map_file,conf_dir}` | `src/servers/hdmap_ecs.py:255-309`，`src/helpers/map_helper.py:51-76` |
| 端口 | gRPC 50051（API + 健康） | `Dockerfile` 各 runtime 阶段 `EXPOSE 50051` |
| 环境变量 | 构建期 `BUILD_TARGET=prod|dev`、`HDMAP_ENABLED_SCENES`（烧成 ENV）；运行期 `-e HDMAP_ENABLED_SCENES=<scene>` 再给一次；`DATA_PATH=/app/data` | `Dockerfile:329-330`，`service.yaml:81` |
| 启动命令 | `tini -- /app/scripts/check_log_volume.sh /app/bin/hdmap_ecs_app.bin --data_path=/app/data`（prod） | `Dockerfile` runtime-prod |
| 健康检查 | `grpc_health_probe -addr=localhost:50051`（镜像自带） | `Dockerfile` HEALTHCHECK |
| 构建期网络 | `docker.fabu.ai:5000`（ubuntu:20.04、grpc-health-probe、dockerfile 语法前端）、`mirrors.aliyun.com`、`astral.sh`（uv）、PyPI、GitHub（OSQP、skywalking）；地图 `map.fabu.ai:8001`；源码 `git.fabu.ai`（HTTP） | `Dockerfile:1,24,32,81,94`，`docker/build/installers/*` |
| LFS | 10 个 `.so`（`src/externals/libhdmap/{py3,py2}/lib_hdmap_pyutils.so`、`lib/*.so*`）；指针文件会在 `builder` 的 `import libhdmap` 自检失败 | `.gitattributes`，`Dockerfile:167` |
| 需另下载 | `data/map/<map_dir>/map.bin`（不入库；URL/md5 见 `data/map-assets.yaml` 或发布记录） | `.gitignore` |
| 平台约束 | bash（`declare -A`、`mapfile`、GNU getopt、`md5sum`）；libhdmap 仅 Linux x86_64 | `build_scene_image.sh:41,57,208` |
| 场景选择 | `--scenes <scene>` + `HDMAP_ENABLED_SCENES` | 同上 |
| 耗时/内存 | 首次 10–20 分钟；WSL 建议 12 GB | 实测 2026-09-16 |
| 自证 | `docker run --rm --entrypoint sh <IMG> -c 'md5sum /app/data/conf/hdmap_lib/<conf_dir>/scene_element.json; ls /app/data/map/<map_dir>; env | grep HDMAP_ENABLED_SCENES'` | — |

已落地手册：`/Users/wa/fabu/code/change-summaries/tuas-landmarks/tuas-landmarks-docker-deploy-guide.md`（tuas 场景，B 机 Windows）。
