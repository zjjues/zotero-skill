# Zotero Research Automation

这个项目用于按给定主题搜索公开学术元数据 API，去重、排序候选论文，并在用户明确确认后导入 Zotero Library。

支持两类工具：

- `research_to_zotero.py`: 给定主题自动搜索论文，dry-run 预览，确认后批量导入 Zotero。
- `zotero_add.py`: 通过 DOI 或手动元数据添加单篇 `journalArticle`。

项目只使用 OpenAlex、Crossref、arXiv、Semantic Scholar 等公共元数据 API；不爬 Google Scholar，不绕过出版社付费墙，不下载付费 PDF。

## 安装

```bash
cd /home/cring/zotero-cli
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 配置 `.env`

复制示例文件：

```bash
cp .env.example .env
```

编辑 `.env`：

```env
ZOTERO_USER_ID=10013463
ZOTERO_API_KEY=your_zotero_api_key
ZOTERO_LIBRARY_TYPE=user
ZOTERO_COLLECTION_NAME=Auto Imported Papers

# Optional
SEMANTIC_SCHOLAR_API_KEY=
OPENALEX_MAILTO=your_email@example.com
```

API key 必须有 Zotero 写入权限。不要把 `.env` 提交到 Git；本项目的 `.gitignore` 已忽略 `.env`。

Group Library 可设置：

```env
ZOTERO_LIBRARY_TYPE=group
ZOTERO_GROUP_ID=your_group_id
```

## Dry Run 搜索

默认就是 dry-run，不会写入 Zotero：

```bash
python research_to_zotero.py \
  --topic "retrieval augmented generation evaluation" \
  --limit 20 \
  --since 2020 \
  --dry-run
```

指定多个来源：

```bash
python research_to_zotero.py \
  --topic "graph neural networks for drug discovery" \
  --limit 20 \
  --since 2020 \
  --sources openalex arxiv semantic_scholar \
  --dry-run
```

按引用数过滤：

```bash
python research_to_zotero.py \
  --topic "large language model agents" \
  --limit 30 \
  --since 2021 \
  --min-citations 10 \
  --dry-run
```

## 导入 Zotero

只有传入 `--yes` 才会写入 Zotero：

```bash
python research_to_zotero.py \
  --topic "retrieval augmented generation evaluation" \
  --limit 20 \
  --since 2020 \
  --collection "RAG Evaluation" \
  --yes
```

导入前会按 DOI、arXiv ID、OpenAlex ID、Semantic Scholar ID 和标题模糊匹配去重。写入 Zotero 前还会查找已有 DOI 或标题相近的 Zotero 条目，避免 knowingly 创建重复条目。

导入成功后会：

- 放入指定 collection。
- 添加 `auto-imported`、`source:<source>`、`topic:<topic>` 标签。
- 添加 child note，记录搜索主题、来源 API、导入时间、DOI、arXiv/OpenAlex/Semantic Scholar ID、摘要和纳入理由。

Zotero Web API 写入的是线上 Library。Zotero desktop 启用同步后，会自动同步到本地客户端。

## 单篇添加

通过 DOI：

```bash
python zotero_add.py doi "10.1038/s41586-020-2649-2"
```

手动添加：

```bash
python zotero_add.py manual \
  --title "Example Article Title" \
  --author "Jane Doe" \
  --author "Smith, John" \
  --year 2024 \
  --journal "Example Journal"
```

成功后输出 Zotero item key。

## 安全说明

- 不要把 Zotero API key 写进源码。
- 不要提交 `.env`。
- 不爬 Google Scholar。
- 不绕过 publisher paywall。
- 不下载付费 PDF。
- 批量导入前先 dry-run 检查候选列表。

## 故障排查

### Invalid API key

确认 `.env` 中 `ZOTERO_API_KEY` 正确，并且该 key 有目标 Library 的 write 权限。

### Collection creation failed

确认 `ZOTERO_LIBRARY_TYPE`、`ZOTERO_USER_ID` 或 `ZOTERO_GROUP_ID` 正确。Group Library 需要 API key 对该 group 有写入权限。

### No papers found

尝试放宽 `--since`、降低 `--min-citations`、增加 `--limit`，或加入更多来源：

```bash
--sources openalex crossref arxiv semantic_scholar
```

### Duplicates skipped

这是预期行为。工具会优先避免重复导入。可以在 Zotero 中搜索对应 DOI 或标题确认已有条目。

### arXiv rate issues

减少 `--limit`，稍后重试。arXiv API 应避免高频请求。

### Semantic Scholar rate limits

未配置 API key 时更容易限流。可设置：

```env
SEMANTIC_SCHOLAR_API_KEY=your_key
```

或从 `--sources` 中移除 `semantic_scholar`。
