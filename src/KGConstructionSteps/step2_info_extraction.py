# src/steps/step1_info_extraction.py
"""
Step 1: 信息提取步骤
- 从摘要文件中提取实体和关系
- 读取Conclusion_Summary和Method_Summary
- 输出实体关系提取结果
"""

import os
from .base_step import PipelineStep
from src.utils.llm_extractor import LLMExtractor, EntityValidator
from src.utils.entity_processor import add_entity_ids

class InfoExtractionStep(PipelineStep):
    """信息提取步骤 - 从摘要文件提取实体和关系"""

    def execute(self, context, config):
        """执行信息提取"""
        print(f"\n{'=' * 80}")
        print(f"开始执行 Step 1: 信息提取")
        print(f"{'=' * 80}\n")

        paper_id = context['paper_id']
        base_timestamp = self._extract_timestamp(paper_id)

        # ===== 1120修改：读取Step 0从PDF首页核验并固定的论文标题 =====
        paper_title = context.get('paper_title')
        if not paper_title:
            raise ValueError(
                "context中缺少paper_title。请先在Step 0从PDF首页提取并核验论文标题。"
            )
        print(f"[INFO] Paper title: {paper_title}")
        # ===== 1120修改结束 =====

        print(f"[INFO] Paper ID: {paper_id}")
        print(f"[INFO] Timestamp: {base_timestamp}\n")

        # 确保输出目录存在
        os.makedirs(config['extraction_dir'], exist_ok=True)

        # 获取摘要目录（从context或config）
        summary_dir = context.get('summary_dir') or config.get('summary_dir', 
                                                                 os.path.join(config.get('output_dir', 'output'), 'summaries'))

        # 初始化LLM提取器
        extractor = LLMExtractor(config)
        self.validator = EntityValidator()

        # ========== 阶段1：结论提取 ==========
        print("[INFO] ========== 阶段1: 从Conclusion摘要提取实体和关系 ==========\n")

        conclusion_result = self._extract_from_conclusion_summary(
            extractor=extractor,
            paper_id=paper_id,
            base_timestamp=base_timestamp,
            paper_title=paper_title,  # 1120修改：传递固定论文标题
            summary_dir=summary_dir,
            config=config
        )

        # ========== 阶段2：方法提取 ==========
        print("[INFO] ========== 阶段2: 从Method摘要提取实体和关系 ==========\n")

        method_result = self._extract_from_method_summary(
            extractor=extractor,
            paper_id=paper_id,
            base_timestamp=base_timestamp,
            paper_title=paper_title,  # 1120修改：传递固定论文标题
            summary_dir=summary_dir,
            config=config
        )

        # ===== 1120修改：仅在成功获得有效提取结果时保存 =====
        if method_result and method_result.strip():
            self._save_extraction_result(
                paper_id=paper_id,
                section='Method',
                result=method_result,
                config=config
            )
        else:
            print("[WARNING] Method摘要不存在或提取结果为空，跳过文件保存")
        # ===== 1120修改结束 =====

        # 更新上下文
        context['conclusion_entities'] = conclusion_result
        context['method_entities'] = method_result
        context['base_timestamp'] = base_timestamp

        print(f"\n{'=' * 80}")
        print(f"✅ Step 1 完成: 信息提取")
        print(f"{'=' * 80}\n")

    def _extract_from_conclusion_summary(self, extractor, paper_id,
                                         base_timestamp, paper_title, summary_dir, config):
        """
        从Conclusion摘要文件提取实体和关系
        """
        extraction_dir = config['extraction_dir']
        output_filename = f"{paper_id}_Conclusion_ER.txt"
        output_path = os.path.join(extraction_dir, output_filename)

        # 如果文件已存在，直接读取返回
        if os.path.exists(output_path):
            print(f"[INFO] 检查已有提取文件: {output_filename}\n")
            with open(output_path, 'r', encoding='utf-8') as f:
                cached_result = f.read()

            # ===== 1120修改：仅复用论文标题与固定标题一致的已有结果 =====

            try:
                self._validate_paper_title(cached_result, paper_title, output_filename)

                # ===== 1120修改：已有文件也执行结构质检，支持人工修改后重新检查 =====
                cached_result = self.validator.validate_and_fix(
                    cached_result, base_timestamp
                )
                self._validate_paper_title(cached_result, paper_title, output_filename)

                # 将结构质检后的结果写回原文件
                with open(output_path, 'w', encoding='utf-8') as f:
                    f.write(cached_result)
                # ===== 1120修改结束 =====

                print("[INFO] 已有提取结果标题一致，已完成结构质检并跳过LLM提取。")
                return cached_result
            except ValueError as e:

                print(f"[WARNING] {e}")
                print("[WARNING] 已有提取结果标题不一致，将重新提取。")
            # ===== 1120修改结束 =====

        # ========== 读取Conclusion摘要文件 ==========
        summary_filename = f"{paper_id}_Conclusion_Summary.txt"
        summary_path = os.path.join(summary_dir, summary_filename)

        if not os.path.exists(summary_path):
            print(f"[ERROR] ❌ 摘要文件不存在: {summary_path}")
            print("[ERROR] 请先运行Step 0生成摘要\n")
            return ""

        print(f"[INFO] 读取摘要文件: {summary_filename}")
        with open(summary_path, 'r', encoding='utf-8') as f:
            summary_text = f.read()

        if not summary_text.strip():
            print("[ERROR] ❌ 摘要文件为空\n")
            return ""

        print("[INFO] ✅ 摘要文件读取成功")

        # ========== 使用LLM提取实体和关系 ==========
        print("\n[INFO] 使用LLM从摘要中提取实体和关系...")
        result = extractor.extract_entities_and_relations(
            summary_text,
            'conclusion',
            paper_title  # 1120修改：将固定标题传入实体提取提示词
        )

        # 添加实体ID
        result = add_entity_ids(result, base_timestamp, 'conclusion')

        result = self.validator.validate_and_fix(result, base_timestamp)

        # ===== 1120修改：核验论文节点和关系均使用固定标题 =====
        self._validate_paper_title(result, paper_title, output_filename)
        # ===== 1120修改结束 =====

        # 保存到文件
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(result)

        print(f"[INFO] ✅ 已保存: {output_filename}")
        print("[INFO] ✅ Conclusion实体关系提取完成\n")

        return result

    def _extract_from_method_summary(self, extractor, paper_id,
                                     base_timestamp, paper_title, summary_dir, config):
        """
        从Method摘要文件提取实体和关系
        """
        extraction_dir = config['extraction_dir']
        output_filename = f"{paper_id}_Method_ER.txt"
        output_path = os.path.join(extraction_dir, output_filename)

        # 如果文件已存在，直接读取返回
        if os.path.exists(output_path):
            print(f"[INFO] 检查已有提取文件: {output_filename}\n")
            with open(output_path, 'r', encoding='utf-8') as f:
                cached_result = f.read()

            # ===== 1120修改：仅复用论文标题与固定标题一致的已有结果 =====

            try:
                self._validate_paper_title(cached_result, paper_title, output_filename)

                # ===== 1120修改：已有文件也执行结构质检，支持人工修改后重新检查 =====
                cached_result = self.validator.validate_and_fix(
                    cached_result, base_timestamp
                )
                self._validate_paper_title(cached_result, paper_title, output_filename)
                # ===== 1120修改结束 =====

                print("[INFO] 已有提取结果标题一致，已完成结构质检并跳过LLM提取。")
                return cached_result
            except ValueError as e:

                print(f"[WARNING] {e}")
                print("[WARNING] 已有提取结果标题不一致，将重新提取。")
            # ===== 1120修改结束 =====

        # ========== 读取Method摘要文件 ==========
        summary_filename = f"{paper_id}_Method_Summary.txt"
        summary_path = os.path.join(summary_dir, summary_filename)

        if not os.path.exists(summary_path):
            print(f"[ERROR] ❌ 摘要文件不存在: {summary_path}")
            print("[ERROR] 请先运行Step 0生成摘要\n")
            return ""

        print(f"[INFO] 读取摘要文件: {summary_filename}")
        with open(summary_path, 'r', encoding='utf-8') as f:
            summary_text = f.read()

        if not summary_text.strip():
            print("[ERROR] ❌ 摘要文件为空\n")
            return ""

        print("[INFO] ✅ 摘要文件读取成功")

        # ========== 使用LLM提取实体和关系 ==========
        print("\n[INFO] 使用LLM从摘要中提取实体和关系...")
        result = extractor.extract_entities_and_relations(
            summary_text,
            'method',
            paper_title  # 1120修改：将固定标题传入实体提取提示词
        )

        # 添加实体ID
        result = add_entity_ids(result, base_timestamp, 'method')

        # ========== 新增：节点完整性检查和修复 ==========
        result = self.validator.validate_and_fix(result, base_timestamp)

        # ===== 1120修改：核验论文节点和关系均使用固定标题 =====
        self._validate_paper_title(result, paper_title, output_filename)
        # ===== 1120修改结束 =====

        return result

    # ===== 1120修改：核验实体提取结果中的论文节点和关系标题 =====
    def _validate_paper_title(self, result, paper_title, result_name):
        import re

        node_pattern = re.compile(
            r"Node\([^)]*?labels\s*=\s*'论文'\s*,\s*name\s*=\s*'([^']*)'"
        )
        paper_node_titles = node_pattern.findall(result or "")

        if not paper_node_titles:
            raise ValueError(
                f"{result_name}中未找到‘论文’节点，无法确认其标题。"
            )

        wrong_node_titles = [
            title for title in paper_node_titles if title != paper_title
        ]
        if wrong_node_titles:
            raise ValueError(
                f"{result_name}中的论文节点标题与核验标题不一致。"
                f"固定标题：{paper_title}；提取标题：{wrong_node_titles}"
            )

        relationship_pattern = re.compile(
            r"Relationship\(\s*'([^']*)'\s*,\s*'([^']*)'\s*,"
            r"\s*'([^']*)'\s*,\s*'([^']*)'\s*,\s*'([^']*)'\s*\)"
        )
        for match in relationship_pattern.finditer(result or ""):
            start_label, start_name, _, end_label, end_name = match.groups()

            if start_label == '论文' and start_name != paper_title:
                raise ValueError(
                    f"{result_name}中Relationship的论文起点标题不一致：{start_name}"
                )
            if end_label == '论文' and end_name != paper_title:
                raise ValueError(
                    f"{result_name}中Relationship的论文终点标题不一致：{end_name}"
                )

    # ===== 1120修改结束 =====

    def _save_extraction_result(self, paper_id, section, result, config):
        """保存提取结果"""
        extraction_dir = config['extraction_dir']
        output_filename = f"{paper_id}_{section}_ER.txt"
        output_path = os.path.join(extraction_dir, output_filename)

        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(result)

        print(f"[INFO] ✅ 已保存: {output_filename}")

    def _extract_timestamp(self, paper_id):
        """从论文ID中提取时间戳"""
        return paper_id.split("_")[0]

    def get_step_name(self):
        return "信息提取"


