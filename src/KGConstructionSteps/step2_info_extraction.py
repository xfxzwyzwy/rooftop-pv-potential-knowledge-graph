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
            summary_dir=summary_dir,
            config=config
        )

        # ========== 阶段2：方法提取 ==========
        print("[INFO] ========== 阶段2: 从Method摘要提取实体和关系 ==========\n")

        method_result = self._extract_from_method_summary(
            extractor=extractor,
            paper_id=paper_id,
            base_timestamp=base_timestamp,
            summary_dir=summary_dir,
            config=config
        )

        # 保存方法提取结果
        self._save_extraction_result(
            paper_id=paper_id,
            section='Method',
            result=method_result,
            config=config
        )

        # 更新上下文
        context['conclusion_entities'] = conclusion_result
        context['method_entities'] = method_result
        context['base_timestamp'] = base_timestamp

        print(f"\n{'=' * 80}")
        print(f"✅ Step 1 完成: 信息提取")
        print(f"{'=' * 80}\n")

    def _extract_from_conclusion_summary(self, extractor, paper_id, 
                                         base_timestamp, summary_dir, config):
        """
        从Conclusion摘要文件提取实体和关系
        """
        extraction_dir = config['extraction_dir']
        output_filename = f"{paper_id}_Conclusion_ER.txt"
        output_path = os.path.join(extraction_dir, output_filename)

        # 如果文件已存在，直接读取返回
        if os.path.exists(output_path):
            print(f"[INFO] 文件已存在，跳过提取: {output_filename}\n")
            with open(output_path, 'r', encoding='utf-8') as f:
                return f.read()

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
            'conclusion'
        )

        # 添加实体ID
        result = add_entity_ids(result, base_timestamp, 'conclusion')

        result = self.validator.validate_and_fix(result, base_timestamp)
        # 保存到文件
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(result)

        print(f"[INFO] ✅ 已保存: {output_filename}")
        print("[INFO] ✅ Conclusion实体关系提取完成\n")

        return result

    def _extract_from_method_summary(self, extractor, paper_id, 
                                     base_timestamp, summary_dir, config):
        """
        从Method摘要文件提取实体和关系
        """
        extraction_dir = config['extraction_dir']
        output_filename = f"{paper_id}_Method_ER.txt"
        output_path = os.path.join(extraction_dir, output_filename)

        # 如果文件已存在，直接读取返回
        if os.path.exists(output_path):
            print(f"[INFO] 文件已存在，跳过提取: {output_filename}\n")
            with open(output_path, 'r', encoding='utf-8') as f:
                return f.read()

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
            'method'
        )

        # 添加实体ID
        result = add_entity_ids(result, base_timestamp, 'method')

        # ========== 新增：节点完整性检查和修复 ==========
        result = self.validator.validate_and_fix(result, base_timestamp)

        return result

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


