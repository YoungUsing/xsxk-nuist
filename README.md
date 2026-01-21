# xsxk-nuist:抢课（？）
### APIs (nuist_xsxk_api.py)
1. 时间同步 `getSRVTime()`
-  返回 `current_time`（服务器时间戳）, `online_count`（在线人数）。
2. 获取图形验证码 `getCaptcha()`
- 返回 `captcha`（Base64编码的验证码图像）, `uuid`（验证码UUID）。
3. 登录 `login(loginname, password, captcha, uuid)`

4. 刷新轮次与获取轮次信息 `refreshBatchList(auth_token, batch_id)`
