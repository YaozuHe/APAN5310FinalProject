# Dream Homes NYC – Metabase 安装与搭建步骤

## 1. 准备数据库（按顺序）
1. 在 pgAdmin 新建空数据库 `dream_homes`
2. 运行 ETL：`python dream_homes_etl.py`（同一文件夹里要有 `dream_homes_schema.sql` 和 `data\` 文件夹，里面放 5 个 rollingsales Excel）
3. 在 pgAdmin 的 Query Tool 里依次运行：
   - `cp5_analyst_queries.sql`
   - `cp5_performance_access.sql`

> 注意：ETL 脚本会先删掉整个数据库里的表和视图再重建。每次重跑 ETL 之后，第 3 步的两个 SQL 文件也要重跑；
> 如果 `cp5_performance_access.sql` 报 "role already exists"，把文件里的 `CREATE ROLE` 三行跳过即可。

## 2. 安装并启动 Metabase（Windows）
1. 安装 Java 21：https://adoptium.net （选 Temurin 21 LTS，Windows x64 .msi）
2. 下载 Metabase 开源版 jar：https://www.metabase.com/start/oss/jar
3. 把 `metabase.jar` 放进一个新文件夹，在这个文件夹里打开 PowerShell，运行：
   ```
   java -jar metabase.jar
   ```
   第一次启动要 1–2 分钟，看到 "Metabase Initialization COMPLETE" 就好了。窗口不要关。
4. 浏览器打开 http://localhost:3000 ，按提示创建管理员账号。
   到 "Add your data" 那一步选 **I'll add my data later**（脚本会自动连数据库）。

## 3. 自动建 dashboard
1. `pip install requests`
2. 打开 `build_metabase_dashboard.py`，改最上面的设置：
   - `METABASE_EMAIL` / `METABASE_PASSWORD`：第 2 步创建的管理员账号
   - `DB` 里的 `password`：你自己的 PostgreSQL 密码
3. 把 `cp5_analyst_queries.sql` 放在脚本同一文件夹，运行：
   ```
   python build_metabase_dashboard.py
   ```
4. 运行结束会打印 dashboard 链接，打开就能看到。

如果脚本报错，会打印出 Metabase 返回的错误信息，把整段复制下来发给我。

## 4. 建好之后有什么
- **Dream Homes NYC / Executive Dashboard**：3 个 KPI、月度趋势、各区均价、房产类型、前 10 社区、经纪人排行；顶部有 Borough 和 Property type 两个筛选器
- **Dream Homes NYC / Analyst Query Library**：8 个分析查询（Q1–Q8），点开就能运行，也可以在 Metabase 的 SQL 编辑器里改

## 5. 截图（交 CP5 用）
打开 Executive Dashboard，等图表都加载完，整页截图即可（Windows：Win + Shift + S）。
再截一张 Analyst Query Library 里某个查询的结果页，用来展示分析师的使用方式。
