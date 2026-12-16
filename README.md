# 校园课表提醒

上传教务/企业微信的课表、考试截图，自动识别并按周保存；上课、考试前通过 QQ邮箱 发消息提醒。每个浏览器按 cookie 独立保存数据，互不影响。

## 部署（Render）
1. 把本目录所有文件上传到一个 GitHub 公开仓库（github.com → New repository → Add file → Upload files）。
2. 打开 render.com，用 GitHub 登录 → New → Blueprint → 选择该仓库 → Apply。
3. 构建完成后得到 `https://campus-reminder-xxxx.onrender.com` 永久链接。

## 说明
- Render 免费版闲置约 15 分钟会休眠，首次访问需等几十秒唤醒；可用 cron-job.org 定时访问保持在线。
- 免费版磁盘为临时盘，重新部署后数据会重置，重新上传一次截图即可。
