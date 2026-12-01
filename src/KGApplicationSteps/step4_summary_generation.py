# Pipeline/src/KGApplicationSteps/step4_summary_generation.py
import os
import json
import math
import time
from datetime import datetime
from collections import defaultdict


from openai import OpenAI
from src.utils.api_usage_tracker import usage_value
from src.utils.txt_to_flowchart import parse_log, build_flowchart, generate_png, FUNC_DISPLAY


_OMIT_FROM_LLM = object()


def _compact_value_for_llm(value, field_name=""):
    """构造清洁日志/LLM输入时，完全剔除逐小时中间序列。

    - 所有 hourly_* 字段直接省略，不发送原始数组，也不发送统计摘要；
    - 其他超过100项的长列表仍按原有逻辑压缩；
    - 原始 execution_log 和完整 query 日志不修改。
    """
    if field_name.lower().startswith("hourly_"):
        return _OMIT_FROM_LLM

    if isinstance(value, dict):
        compact = {}
        for key, item in value.items():
            compact_item = _compact_value_for_llm(item, str(key))
            if compact_item is not _OMIT_FROM_LLM:
                compact[str(key)] = compact_item
        return compact

    # 兼容 numpy array / pandas Series 等具有 tolist() 的对象
    if not isinstance(value, (str, bytes, list, tuple)) and hasattr(value, "tolist"):
        try:
            return _compact_value_for_llm(value.tolist(), field_name)
        except Exception:
            pass

    if isinstance(value, (list, tuple)):
        if len(value) > 100:
            numeric_values = []
            for item in value:
                # 兼容 numpy 数值标量
                if not isinstance(item, (int, float)) and hasattr(item, "item"):
                    try:
                        item = item.item()
                    except Exception:
                        pass
                if isinstance(item, (int, float)) and not isinstance(item, bool):
                    number = float(item)
                    if math.isfinite(number):
                        numeric_values.append(number)

            compact = {
                "说明": "原始长列表未发送给大模型，仍保留在本地详细计算记录中",
                "记录数": len(value),
            }
            if numeric_values:
                compact.update({
                    "最小值": round(min(numeric_values), 4),
                    "最大值": round(max(numeric_values), 4),
                    "平均值": round(sum(numeric_values) / len(numeric_values), 4),
                })
            return compact

        return [
            _compact_value_for_llm(item, field_name)
            for item in value
        ]

    # 兼容 numpy 数值标量
    if not isinstance(value, (str, bytes)) and hasattr(value, "item"):
        try:
            return value.item()
        except Exception:
            pass

    # 防止非逐小时字段中出现异常长文本
    if isinstance(value, str) and len(value) > 4000:
        return value[:4000] + f"...[文本过长，已截断；原长度{len(value)}字符]"

    return value


def _format_llm_value(value):
    return json.dumps(
        _compact_value_for_llm(value),
        ensure_ascii=False,
        default=str
    )


class SummaryGenerationStep:
    """Step4: 图文汇总生成 - 写日志、生成可视化图表、生成LLM文字汇总"""

    def get_step_name(self):
        return "图文汇总生成"

    def execute(self, context):
        config        = context.get('config', {})
        output_dir    = config.get('output_dir', 'output')
        os.makedirs(output_dir, exist_ok=True)

        timestamp = datetime.now().strftime('%Y%m%d%H%M%S')

        # ── 1. 写日志 ──────────────────────────────────────────────────────────
        log_path = self._write_log(context, output_dir, timestamp)
        # ── 新增：1.1 写清洁版日志 (与 Summary 对应) ──
        clean_log_path = self._write_clean_log(context, output_dir, timestamp)

        # ── 2. 生成图表 ────────────────────────────────────────────────────────
        # chart_path = self._generate_chart(context, output_dir, timestamp)
        chart_path = self._generate_chart(context, output_dir, timestamp, clean_log_path)
        # ── 3. 生成文字汇总（LLM）─────────────────────────────────────────────
        summary_path = self._generate_text_summary(context, clean_log_path, output_dir,
                                                    timestamp, config)

        context['summary_log_path']   = log_path
        context['summary_chart_path'] = chart_path
        context['summary_text_path']  = summary_path

        # print(f"📄 日志已保存:   {log_path}")
        # print(f"📊 图表已保存:   {chart_path}")
        # print(f"📝 文字汇总已保存: {summary_path}")

    # ══════════════════════════════════════════════════════════════════════════
    # 1. 日志写入（从 kg_Application_main.py 移入）
    # ══════════════════════════════════════════════════════════════════════════
    def _write_log(self, context, output_dir, timestamp):
        user_query          = context.get('user_query', '')
        confirmed_node_name = context.get('confirmed_node_name', '')
        confirmed_node_score = context.get('confirmed_node_score', 0)
        successful_paths    = context.get('successful_paths', [])
        failed_paths        = context.get('failed_paths', [])
        path_times          = context.get('path_times', {})

        log_filename = f"query_{timestamp}.txt"
        log_path     = os.path.join(output_dir, log_filename)

        with open(log_path, 'w', encoding='utf-8') as f:
            f.write(f"查询: {user_query}\n")
            f.write(f"确认节点: {confirmed_node_name} (相似度: {confirmed_node_score:.4f})\n")
            f.write(f"{'=' * 50}\n")

            # 按路径分组输出
            path_logs = defaultdict(list)
            for entry in context.get('execution_log', []):
                pi = entry.get('path_index', '?')
                path_logs[pi].append(entry)

            for pi in sorted(path_logs.keys(),
                             key=lambda x: x if isinstance(x, int) else 999):
                elapsed = path_times.get(pi, 0)
                f.write(f"\n--- 路径 {pi} (耗时: {elapsed:.2f}s) ---\n")
                for entry in path_logs[pi]:
                    status = entry['status']
                    if status == 'success':
                        f.write(f"\n[成功] 函数: {entry['function']}\n")
                        f.write(f"  输入: {entry.get('inputs', {})}\n")

                        metadata = entry.get('metadata')
                        if metadata:
                            f.write(f"  元数据: {metadata}\n")

                        f.write(f"  输出: {entry['result']}\n")
                    elif status == 'skipped_by_user_input':
                        f.write(f"\n[跳过] 函数: {entry['function']}\n")
                        f.write(f"  原因: {entry.get('reason', '用户直接提供输出值')}\n")
                        f.write(f"  输出: {entry.get('result', {})}\n")
                    else:
                        f.write(f"\n[失败] 函数: {entry['function']}\n")
                        f.write(f"  输入: {entry.get('inputs', {})}\n")
                        f.write(f"  错误: {entry.get('error', '未知错误')}\n")

            times = [path_times[i] for i in successful_paths + failed_paths
                     if i in path_times]
            if times:
                f.write(f"\n平均执行时间: {sum(times) / len(times):.2f}s\n")
                f.write(f"总执行时间: {sum(times):.2f}s\n")

            f.write(f"\n{'=' * 50}\n")
            f.write(f"成功路径: {successful_paths}\n")
            f.write(f"失败路径: {failed_paths}\n")

        return log_path

    def _write_clean_log(self, context, output_dir, timestamp):
        """生成精简美观的清洁版日志"""
        user_query = context.get('user_query', '')
        confirmed_node_name = context.get('confirmed_node_name', '')
        successful_paths = context.get('successful_paths', [])
        masked_path_ids = context.get('masked_path_ids', [])
        path_times = context.get('path_times', {})
        execution_log = context.get('execution_log', [])

        clean_log_filename = f"clean_log_{timestamp}.txt"
        clean_log_path = os.path.join(output_dir, clean_log_filename)

        # 1. 先按路径 ID 对 log 进行归类
        path_groups = defaultdict(list)
        for entry in execution_log:
            pi = entry.get('path_index')
            if pi in successful_paths and pi not in masked_path_ids:
                path_groups[pi].append(entry)

        with open(clean_log_path, 'w', encoding='utf-8') as f:
            f.write(f"☀️ 光伏潜力评估计算报告\n")
            f.write(f"生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"{'=' * 80}\n")
            f.write(f"【用户查询】: {user_query}\n")
            f.write(f"【计算目标】: {confirmed_node_name}\n")
            f.write(f"{'=' * 80}\n\n")

            # 2. 遍历归类好的路径
            for pi in sorted(path_groups.keys()):
                entries = path_groups[pi]
                elapsed = path_times.get(pi, 0)

                # 路径头部：只在这里显示一次路径 ID 和总耗时
                f.write(f"📂 [路径 {pi}] --------------------------------------------------\n")
                f.write(f"📊 路径总耗时: {elapsed:.2f}s\n\n")

                # 路径内部：按步骤排列算子
                for i, entry in enumerate(entries, 1):
                    func_name = entry['function']
                    status = entry['status']

                    if status == 'skipped_by_user_input':
                        f.write(f"  步骤 {i}: {func_name} [⏭️ 跳过 — 用户直接提供值]\n")
                        f.write(f"    📤 输出: {_format_llm_value(entry.get('result', {}))}\n")
                        f.write(f"    {'-' * 40}\n")
                    else:
                        inputs = _format_llm_value(entry.get('inputs', {}))
                        result = _format_llm_value(entry.get('result'))
                        metadata = entry.get('metadata', {})

                        f.write(f"  步骤 {i}: {func_name}\n")
                        f.write(f"    📥 输入: {inputs}\n")

                        if metadata:
                            f.write(f"    📌 元数据: {_format_llm_value(metadata)}\n")

                        f.write(f"    📤 输出: {result}\n")
                        f.write(f"    {'-' * 40}\n")

                f.write(f"\n")  # 路径结束后留空，增加区分度

            f.write(f"\n[报告结束] - 本报告仅保留高精度及有效计算路径")

        return clean_log_path
    # ══════════════════════════════════════════════════════════════════════════
    # 2. 图表生成
    # ══════════════════════════════════════════════════════════════════════════
    def _generate_chart(self, context, output_dir, timestamp, log_path):
        """
        调用 txt_to_flowchart 将已写好的日志解析为 HTML 流程图并渲染成 PNG。
        若 PNG 渲染失败（未安装 Playwright/wkhtmltoimage），则保留 HTML。
        """
        chart_filename = f"chart_{timestamp}.png"
        chart_path = os.path.join(output_dir, chart_filename)

        try:
            parsed = parse_log(log_path)

            # 11124修改：将意图识别确认的目标节点传递给流程图
            confirmed_node = (
                context.get('confirmed_node_name')
                or parsed.get('confirm_node', '')
            )

            fc = build_flowchart(
                parsed,
                confirmed_node=confirmed_node
            )

            generate_png(fc, chart_path)
        except Exception as e:
            print(f"⚠️  流程图生成失败: {e}")

        return chart_path

    # ══════════════════════════════════════════════════════════════════════════
    # 3. LLM 文字汇总
    # ══════════════════════════════════════════════════════════════════════════
    def _generate_text_summary(self, context, log_path, output_dir,
                                timestamp, config):
        """读取日志内容，调用大模型生成文字汇总，保存为 summary_**.txt"""
        # ===== 20260225修改：只向LLM传递成功路径的内容 =====
        successful_paths = context.get('successful_paths', [])
        masked_path_ids = context.get('masked_path_ids', [])  # 🔥 获取屏蔽名单
        execution_log = context.get('execution_log', [])
        path_times = context.get('path_times', {})

        lines = []
        for entry in execution_log:
            pi = entry.get('path_index')
            # 只向LLM传递成功且未屏蔽路径的内容
            if pi not in successful_paths or pi in masked_path_ids:
                continue
            status = entry['status']
            elapsed = path_times.get(pi, 0)
            if status == 'success':
                lines.append(f"\\n--- 路径 {pi} (耗时: {elapsed:.2f}s) ---")
                lines.append(f"[成功] 函数: {entry['function']}")
                # 仅压缩发给LLM的输入/输出；原始 execution_log 不做修改。
                lines.append(f"  输入: {_format_llm_value(entry.get('inputs', {}))}")

                metadata = entry.get('metadata', {})
                if metadata:
                    lines.append(f"  元数据: {_format_llm_value(metadata)}")

                lines.append(f"  输出: {_format_llm_value(entry.get('result'))}")
            elif status == 'skipped_by_user_input':
                lines.append(f"\\n--- 路径 {pi} (耗时: {elapsed:.2f}s) ---")
                lines.append(f"[跳过] 函数: {entry['function']} (用户直接提供输出值)")
                lines.append(f"  输出: {_format_llm_value(entry.get('result', {}))}")

        log_content = "\n".join(lines)
        # ── 将原始函数名替换为中文显示名，与图表保持一致 ──
        for raw_name, display_name in FUNC_DISPLAY.items():
            log_content = log_content.replace(raw_name, display_name)
        # ===== 20260225修改结束 =====

        # ── 读取提示词 ─────────────────────────────────────────────────────
        prompts_dir      = config.get('prompts_dir', 'prompts')
        prompt_file_path = os.path.join(prompts_dir, 'SummaryGeneration_Prompt.txt')

        try:
            with open(prompt_file_path, 'r', encoding='utf-8') as f:
                prompt_template = f.read().strip()
        except Exception as e:
            raise Exception(f"读取提示词文件失败: {e}")

        # ── 填充提示词 ─────────────────────────────────────────────────────
        prompt = prompt_template.format(
            user_query=context.get('user_query', ''),
            node_name=context.get('confirmed_node_name', ''),
            log_content=log_content,
        )

        # 仅记录字符数用于诊断；这不是token数量。
        print(
            f"📝 摘要请求已压缩：prompt约 {len(prompt):,} 个字符；"
            "所有 hourly_* 逐小时中间数据字段均已从摘要输入中完全剔除。"
        )

        # ── 调用大模型 ─────────────────────────────────────────────────────
        client = OpenAI(
            api_key=config.get('dashscope_api_key', ''),
            base_url="https://dashscope.aliyuncs.com/compatible-mode/v1"
        )
        model       = config.get('extraction_model', 'qwen-turbo')
        temperature = config.get('extraction_temperature', 0.1)
        max_tokens  = config.get('extraction_max_tokens', 2000)

        # ===== 1120修改 开始：监测Step4摘要生成API的Token、耗时和费用 =====
        api_started = time.perf_counter()
        completion = client.chat.completions.create(
            model=model,
            messages=[
                {'role': 'system', 'content': 'You are a helpful assistant.'},
                {'role': 'user',   'content': prompt},
            ],
            temperature=temperature,
            max_tokens=max_tokens,
            stream=False,
        )
        api_elapsed = time.perf_counter() - api_started

        usage = getattr(completion, 'usage', None)
        api_usage_tracker = config.get('_api_usage_tracker')
        if api_usage_tracker is not None and usage is not None:
            input_tokens = usage_value(usage, 'prompt_tokens', 'input_tokens')
            output_tokens = usage_value(usage, 'completion_tokens', 'output_tokens')
            total_tokens = usage_value(usage, 'total_tokens') or (input_tokens + output_tokens)
            api_usage_tracker.record(
                stage='step4_summary_generation',
                model=model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                total_tokens=total_tokens,
                elapsed_seconds=api_elapsed
            )
        elif api_usage_tracker is not None:
            print("⚠️ Step4摘要API已返回，但响应中没有usage字段，无法准确登记Token和费用。")
        # ===== 1120修改 结束 =====

        summary_text = completion.choices[0].message.content

        # ── 保存汇总文字 ───────────────────────────────────────────────────
        summary_filename = f"summary_{timestamp}.txt"
        summary_path     = os.path.join(output_dir, summary_filename)
        with open(summary_path, 'w', encoding='utf-8') as f:
            f.write(summary_text)

        return summary_path
