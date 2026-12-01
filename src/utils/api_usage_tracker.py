# 1110修改：API Token、费用和处理时间统计
import csv
import os
from datetime import datetime


class APIUsageTracker:
    """记录单篇论文的API用量；每次成功调用后立即持久化明细。"""

    DETAIL_FIELDS = [
        'run_id', 'paper_id', 'stage', 'model', 'input_tokens',
        'output_tokens', 'total_tokens', 'elapsed_seconds',
        'currency', 'estimated_cost'
    ]

    def __init__(self, paper_id, output_dir, pricing):
        self.paper_id = paper_id
        self.run_id = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
        self.output_dir = output_dir
        self.pricing = pricing or {}
        self.records = []
        self.detail_path = os.path.join(output_dir, 'api_usage_details.csv')
        self.summary_path = os.path.join(output_dir, 'api_usage_summary.csv')
        self._summary_saved = False
        os.makedirs(self.output_dir, exist_ok=True)

    def record(self, stage, model, input_tokens=0, output_tokens=0,
               total_tokens=None, elapsed_seconds=0.0):
        input_tokens = int(input_tokens or 0)
        output_tokens = int(output_tokens or 0)
        if total_tokens is None:
            total_tokens = input_tokens + output_tokens
        total_tokens = int(total_tokens or 0)

        price = self.pricing.get(model, {})
        currency = price.get('currency', '')
        input_rate = price.get('input_per_million')
        output_rate = price.get('output_per_million', 0)
        cost = None
        if input_rate is not None and output_rate is not None:
            cost = (input_tokens * float(input_rate) +
                    output_tokens * float(output_rate)) / 1_000_000

        record = {
            'run_id': self.run_id,
            'paper_id': self.paper_id,
            'stage': stage,
            'model': model,
            'input_tokens': input_tokens,
            'output_tokens': output_tokens,
            'total_tokens': total_tokens,
            'elapsed_seconds': round(float(elapsed_seconds or 0), 4),
            'currency': currency,
            'estimated_cost': round(cost, 8) if cost is not None else '',
        }
        self.records.append(record)
        # 1110修改：成功API调用后立即追加明细，不再等整条流水线结束
        self._append_csv(self.detail_path, self.DETAIL_FIELDS, [record])

    def save(self, pipeline_seconds=0.0):
        """保存本次运行汇总，并更新该论文跨所有 run_id 的累计汇总。"""
        if self._summary_saved:
            return

        os.makedirs(self.output_dir, exist_ok=True)

        run_summary = {
            'summary_type': 'run',
            'run_id': self.run_id,
            'paper_id': self.paper_id,
            'api_calls': len(self.records),
            'total_input_tokens': sum(x['input_tokens'] for x in self.records),
            'total_output_tokens': sum(x['output_tokens'] for x in self.records),
            'total_tokens': sum(x['total_tokens'] for x in self.records),
            'api_time_seconds': round(sum(x['elapsed_seconds'] for x in self.records), 4),
            'pipeline_processing_seconds': round(float(pipeline_seconds), 4),
            'estimated_cost_cny': round(sum(
    float(x['estimated_cost']) for x in self.records
    if x['currency'] == 'CNY' and x['estimated_cost'] != ''
), 8),
        }

        # 读取已有汇总：保留其他论文及本论文此前的 run 记录，
        # 但替换本次 run 的旧行，避免重复执行 save() 造成重复汇总。
        existing_rows = []
        if os.path.exists(self.summary_path) and os.path.getsize(self.summary_path) > 0:
            with open(self.summary_path, 'r', newline='', encoding='utf-8-sig') as f:
                existing_rows = list(csv.DictReader(f))

        # 1110修改：兼容旧版汇总表。旧版没有 summary_type 列值的运行记录统一标记为 run。
        normalized_rows = []
        seen_run_ids = set()
        for row in existing_rows:
            if not row.get('summary_type'):
                row['summary_type'] = 'run'

            # 删除本论文旧的累计行；累计行会在下方根据明细重新生成。
            if row.get('paper_id') == self.paper_id and row.get('summary_type') == 'paper_total':
                continue

            # 同一 run_id 只保留一条，避免旧版/重复 save 产生重复行。
            if row.get('paper_id') == self.paper_id and row.get('summary_type') == 'run':
                rid = row.get('run_id')
                if rid in seen_run_ids:
                    continue
                seen_run_ids.add(rid)

            normalized_rows.append(row)

        existing_rows = [
            row for row in normalized_rows
            if not (
                row.get('paper_id') == self.paper_id
                and row.get('summary_type') == 'run'
                and row.get('run_id') == self.run_id
            )
        ]
        existing_rows.append(run_summary)

        # 从即时持久化的明细 CSV 读取该论文所有运行批次的真实 API 调用。
        detail_rows = []
        if os.path.exists(self.detail_path) and os.path.getsize(self.detail_path) > 0:
            with open(self.detail_path, 'r', newline='', encoding='utf-8-sig') as f:
                detail_rows = [
                    row for row in csv.DictReader(f)
                    if row.get('paper_id') == self.paper_id
                ]

        def number(value):
            try:
                return float(value or 0)
            except (TypeError, ValueError):
                return 0.0

        # 累计流水线时间按已有 run 汇总行累加；API 指标直接按明细表累计。
        paper_run_rows = [
            row for row in existing_rows
            if row.get('paper_id') == self.paper_id
            and row.get('summary_type', 'run') == 'run'
        ]

        paper_total = {
            'summary_type': 'paper_total',
            'run_id': 'ALL_RUNS',
            'paper_id': self.paper_id,
            'api_calls': len(detail_rows),
            'total_input_tokens': int(sum(number(r.get('input_tokens')) for r in detail_rows)),
            'total_output_tokens': int(sum(number(r.get('output_tokens')) for r in detail_rows)),
            'total_tokens': int(sum(number(r.get('total_tokens')) for r in detail_rows)),
            'api_time_seconds': round(sum(number(r.get('elapsed_seconds')) for r in detail_rows), 4),
            'pipeline_processing_seconds': round(
                sum(number(r.get('pipeline_processing_seconds')) for r in paper_run_rows), 4
            ),
            'estimated_cost_cny': round(sum(
    number(r.get('estimated_cost')) for r in detail_rows
    if r.get('currency') == 'CNY'
), 8),
        }
        existing_rows.append(paper_total)

        # 统一删除历史汇总中的美元字段
        for row in existing_rows:
            row.pop('estimated_cost_usd', None)

        summary_fields = [
            'summary_type', 'run_id', 'paper_id', 'api_calls',
            'total_input_tokens', 'total_output_tokens', 'total_tokens',
            'api_time_seconds', 'pipeline_processing_seconds',
            'estimated_cost_cny'
        ]

        # 原子替换汇总文件，避免写入中断导致文件损坏。
        temp_path = self.summary_path + '.tmp'
        with open(temp_path, 'w', newline='', encoding='utf-8-sig') as f:
            writer = csv.DictWriter(f, fieldnames=summary_fields)
            writer.writeheader()
            writer.writerows(existing_rows)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, self.summary_path)

        self._summary_saved = True
        print(f"[API统计] 明细：{self.detail_path}")
        print(f"[API统计] 汇总：{self.summary_path}")

    @staticmethod
    def _append_csv(path, fieldnames, rows):
        if not rows:
            return
        write_header = not os.path.exists(path) or os.path.getsize(path) == 0
        with open(path, 'a', newline='', encoding='utf-8-sig') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            if write_header:
                writer.writeheader()
            writer.writerows(rows)
            f.flush()
            os.fsync(f.fileno())


def usage_value(usage, *names):
    """兼容OpenAI SDK对象和DashScope响应对象的usage字段。"""
    if usage is None:
        return 0
    for name in names:
        if isinstance(usage, dict) and name in usage:
            return usage[name] or 0
        value = getattr(usage, name, None)
        if value is not None:
            return value or 0
    return 0
