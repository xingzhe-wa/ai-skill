# javactl — Linux Java 进程查看/管理脚本

解决 Linux 上 Java 进程很多、端口映射不止一个、启动命令繁杂时 `ps -ef|grep java` 输出难以肉眼抓取有效信息的问题。`javactl` 直接输出每个进程的关键信息：PID、启动时间、端口、jar 包启动类、jar 包位置。

## 效果对比

`ps -ef|grep java`（信息淹没）：

![img.png](img.png)

javactl（一目了然）：

![img_1.png](img_1.png)

## 文件

- `javactl.sh` — 主脚本
- `install_javactl.sh` — 安装脚本
- `uninstall_javactl.sh` — 卸载脚本

## 安装（安装到 /usr/local/bin）

1. 创建临时目录 `/data/javatemp`，把三个脚本全部放到该目录下（之前没安装过直接跳到第 3 步）。
2. 先卸载旧版：

   ```bash
   sh uninstall_javactl.sh
   hash -r
   ```

3. 安装：

   ```bash
   sh install_javactl.sh /data/javatemp/javactl.sh /usr/local/bin/javactl
   hash -r
   ```

## 使用

安装后直接执行 `javactl` 即可查看全部 Java 进程的关键信息。
