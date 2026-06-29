# src/steps/step0_summarization.py
"""
Step 0: 摘要生成步骤
- 从PDF提取Method和Conclusion章节原文
- 使用LLM生成摘要
- 保存Method摘要和Conclusion摘要到两个文件
"""

import os
from .base_step import PipelineStep


class SummarizationStep(PipelineStep):
    """摘要生成步骤 - 从PDF生成Method和Conclusion摘要"""

    def __init__(self):
        super().__init__()
        self.client = None  # ✅ 类级别的 client

    def _init_client(self, config):
        """初始化 OpenAI client（只调用一次）"""
        if self.client is None:
            from openai import OpenAI
            self.client = OpenAI(
                api_key=config['dashscope_api_key'],
                base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
                timeout=config.get('doc_api_timeout', 300.0)  # ✅ 从配置读取超时
            )
    def execute(self, context, config):
        """执行摘要生成"""
        print(f"\n{'=' * 80}")
        print(f"开始执行 Step 0: 摘要生成")
        print(f"{'=' * 80}\n")

        paper_id = context['paper_id']
        base_timestamp = self._extract_timestamp(paper_id)

        print(f"[INFO] Paper ID: {paper_id}")
        print(f"[INFO] Timestamp: {base_timestamp}\n")

        # 确保输出目录存在
        summary_dir = config.get('summary_dir', os.path.join(config.get('output_dir', 'output'), 'summaries'))
        os.makedirs(summary_dir, exist_ok=True)

        conclusion_file = os.path.join(summary_dir, f"{paper_id}_Conclusion_Summary.txt")
        method_file = os.path.join(summary_dir, f"{paper_id}_Method_Summary.txt")
        if os.path.exists(conclusion_file) and os.path.exists(method_file):
            print("[INFO] 📋 检测到摘要文件已存在，跳过PDF上传和摘要生成")
            print(f"[INFO]   - {os.path.basename(conclusion_file)}")
            print(f"[INFO]   - {os.path.basename(method_file)}")

            # 读取已有摘要
            with open(conclusion_file, 'r', encoding='utf-8') as f:
                conclusion_summary = f.read()
            with open(method_file, 'r', encoding='utf-8') as f:
                method_summary = f.read()

            # 更新上下文
            context['conclusion_summary'] = conclusion_summary
            context['method_summary'] = method_summary
            context['base_timestamp'] = base_timestamp
            context['summary_dir'] = summary_dir

            print(f"\n{'=' * 80}")
            print(f"✅ Step 0 完成: 摘要生成（使用已有文件）")
            print(f"{'=' * 80}\n")
            return
        # ========== 需要生成摘要，开始处理 ==========
        # ========== 阶段1：上传PDF ==========
        pdf_path = self._get_pdf_path(paper_id, config)
        if not pdf_path or not os.path.exists(pdf_path):
            print(f"[ERROR] ❌ PDF文件不存在: {pdf_path}")
            return

        # ✅ 初始化 OpenAI client（加在这里！）
        self._init_client(config)
        print("[INFO] ========== 阶段1: 上传PDF ==========\n")

        file_id = self._upload_pdf(pdf_path, config)

        if not file_id:
            print("[ERROR] ❌ PDF上传失败，无法继续")
            return

        # ========== 阶段2：生成Conclusion摘要 ==========
        print("[INFO] ========== 阶段2: 生成Conclusion摘要 ==========\n")

        conclusion_summary = self._generate_conclusion_summary(
            file_id=file_id,
            paper_id=paper_id,
            summary_dir=summary_dir,
            config=config
        )

        # ========== 阶段3：生成Method摘要 ==========
        print("[INFO] ========== 阶段3: 生成Method摘要 ==========\n")

        method_summary = self._generate_method_summary(
            file_id=file_id,
            paper_id=paper_id,
            summary_dir=summary_dir,
            config=config
        )

        # 更新上下文
        context['conclusion_summary'] = conclusion_summary
        context['method_summary'] = method_summary
        context['base_timestamp'] = base_timestamp
        context['pdf_file_id'] = file_id
        context['summary_dir'] = summary_dir

        print(f"\n{'=' * 80}")
        print(f"✅ Step 0 完成: 摘要生成")
        print(f"{'=' * 80}\n")

    def _get_pdf_path(self, paper_id, config):
        """获取PDF文件路径"""
        pdf_dir = config.get('pdf_dir', config.get('input_dir'))

        # 尝试多种可能的文件名
        candidates = [
            f"{paper_id}.pdf",
            f"{paper_id}_paper.pdf",
        ]

        for filename in candidates:
            pdf_path = os.path.join(pdf_dir, filename)
            if os.path.exists(pdf_path):
                return pdf_path

        return None

    def _load_prompt(self, prompt_name, config):
        """
        从文件加载提示词模板
        
        Args:
            prompt_name: 提示词文件名（不含.txt）
            config: 配置字典
        
        Returns:
            提示词模板字符串
        """
        # 获取提示词目录
        prompt_dir = config.get('prompts_dir', '')
        prompt_path = os.path.join(prompt_dir, f"{prompt_name}.txt")

        if not os.path.exists(prompt_path):
            raise FileNotFoundError(f"提示词文件不存在: {prompt_path}")

        with open(prompt_path, 'r', encoding='utf-8') as f:
            prompt_template = f.read()

        return prompt_template

    def _call_llm_with_file(self, prompt, file_id, config):
        """
        调用LLM API生成摘要（带文件上下文）

        Args:
            prompt: 用户的提示词
            file_id: 已上传的PDF文件ID
            config: 配置字典

        Returns:
            LLM生成的文本
        """
        try:
            # 构建消息（使用 qwen-doc-turbo 模型的正确格式）
            messages = [
                {'role': 'system', 'content': 'You are a helpful assistant.'},
                {'role': 'system', 'content': f'fileid://{file_id}'},  # 正确的文件引用格式
                {'role': 'user', 'content': prompt}
            ]

            # 调用API
            completion = self.client.chat.completions.create(
                model=config.get('doc_model', 'qwen-doc-turbo'),  # ✅ 从配置读取模型
                messages=messages,
                stream=False
            )

            return completion.choices[0].message.content

        except Exception as e:
            raise Exception(f"LLM调用错误: {str(e)}")



    def _generate_conclusion_summary(self, file_id, paper_id,
                                     summary_dir, config):
        """
        生成Conclusion摘要
        策略：从Abstract和Conclusion提取原文，使用LLM生成摘要
        """
        output_filename = f"{paper_id}_Conclusion_Summary.txt"
        output_path = os.path.join(summary_dir, output_filename)

        # 如果文件已存在，直接读取返回
        if os.path.exists(output_path):
            print(f"[INFO] 文件已存在，跳过生成: {output_filename}\n")
            with open(output_path, 'r', encoding='utf-8') as f:
                return f.read()



        # ========== 加载提示词模板并生成prompt ==========
        print("\n[INFO] 加载提示词模板...")
        try:
            prompt_template = self._load_prompt('conclusion_summary_prompt', config)
            prompt = prompt_template
            print("[INFO] ✅ 提示词加载成功")
        except Exception as e:
            print(f"[ERROR] ❌ 加载提示词失败: {str(e)}")
            return ""

        # ========== 调用LLM生成摘要 ==========
        print("[INFO] 使用LLM生成Conclusion摘要...")
        try:
            summary = self._call_llm_with_file(prompt, file_id, config)
            print("[INFO] ✅ LLM调用成功")
        except Exception as e:
            print(f"[ERROR] ❌ LLM调用失败: {str(e)}")
            return ""

        # 保存到文件
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(summary)

        print(f"[INFO] ✅ 已保存: {output_filename}")
        print("[INFO] ✅ Conclusion摘要生成完成\n")

        return summary

    def _generate_method_summary(self, file_id, paper_id,
                                 summary_dir, config):
        """
        生成Method摘要
        """
        output_filename = f"{paper_id}_Method_Summary.txt"
        output_path = os.path.join(summary_dir, output_filename)

        # 如果文件已存在，直接读取返回
        if os.path.exists(output_path):
            print(f"[INFO] 文件已存在，跳过生成: {output_filename}\n")
            with open(output_path, 'r', encoding='utf-8') as f:
                return f.read()


        # ========== 加载提示词模板并生成prompt ==========
        print("\n[INFO] 加载提示词模板...")
        try:
            prompt_template = self._load_prompt('method_summary_prompt', config)
            prompt = prompt_template
            print("[INFO] ✅ 提示词加载成功")
        except Exception as e:
            print(f"[ERROR] ❌ 加载提示词失败: {str(e)}")
            return ""

        # ========== 调用LLM生成摘要 ==========
        print("[INFO] 使用LLM生成Method摘要...")
        try:
            summary = self._call_llm_with_file(prompt, file_id, config)  # ✅ 改用新方法
            print("[INFO] ✅ LLM调用成功")
        except Exception as e:
            print(f"[ERROR] ❌ LLM调用失败: {str(e)}")
            return ""

        # 保存到文件
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(summary)

        print(f"[INFO] ✅ 已保存: {output_filename}")
        print("[INFO] ✅ Method摘要生成完成\n")

        return summary

    def _upload_pdf(self, pdf_path, config):
        """上传PDF文件"""
        try:
            from pathlib import Path
            import time

            print(f"[INFO] 上传PDF: {pdf_path}")
            file_size = os.path.getsize(pdf_path) / (1024 * 1024)
            print(f"[INFO] 文件大小: {file_size:.2f} MB")

            # ✅ 重试机制
            max_retries = 3
            for attempt in range(1, max_retries + 1):
                try:
                    print(f"[INFO] 尝试上传 (第 {attempt}/{max_retries} 次)...")

                    file_object = self.client.files.create(  # ✅ 使用类的 client
                        file=Path(pdf_path),
                        purpose="file-extract"
                    )

                    file_id = file_object.id
                    print(f"[INFO] ✅ 上传成功 (File ID: {file_id})\n")
                    return file_id

                except Exception as e:
                    if "timed out" in str(e).lower() and attempt < max_retries:
                        wait_time = attempt * 5
                        print(f"[WARNING] ⚠️ 上传超时，{wait_time}秒后重试...")
                        time.sleep(wait_time)
                    else:
                        raise e

            print("[ERROR] ❌ 达到最大重试次数")
            return None

        except Exception as e:
            print(f"[ERROR] ❌ 上传失败: {e}")
            return None
    def _extract_timestamp(self, paper_id):
        """从论文ID中提取时间戳"""
        return paper_id.split("_")[0]

    def get_step_name(self):
        return "摘要生成"
