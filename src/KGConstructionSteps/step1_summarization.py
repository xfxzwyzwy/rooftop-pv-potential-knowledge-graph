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
        self.paper_id = paper_id  # 1110修改：用于API用量归属
        base_timestamp = self._extract_timestamp(paper_id)

        print(f"[INFO] Paper ID: {paper_id}")
        print(f"[INFO] Timestamp: {base_timestamp}\n")

        # ===== 1120修改：先从PDF首页获取并人工核验论文标题 =====
        # 标题必须来自当前PDF，不能由摘要或实体提取模型自行推断。
        pdf_path = context.get('pdf_path') or self._get_pdf_path(paper_id, config)
        if not pdf_path or not os.path.exists(pdf_path):
            raise FileNotFoundError(f"PDF文件不存在，无法核验论文标题：{pdf_path}")

        paper_title = self._extract_and_confirm_paper_title(pdf_path)
        context['paper_title'] = paper_title
        print(f"[INFO] 已核验并固定 paper_title: {paper_title}\n")
        # ===== 1120修改结束 =====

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

            # ===== 1120修改：无论摘要是否已存在，标题均以PDF首页核验值为准 =====
            conclusion_summary = self._normalize_summary_title(
                conclusion_summary, paper_title
            )
            method_summary = self._normalize_summary_title(
                method_summary, paper_title
            )

            # 将规范化后的摘要同步写回文件，避免旧标题继续传入Step 1。
            with open(conclusion_file, 'w', encoding='utf-8') as f:
                f.write(conclusion_summary)
            with open(method_file, 'w', encoding='utf-8') as f:
                f.write(method_summary)
            # ===== 1120修改结束 =====

            # 更新上下文
            context['paper_title'] = paper_title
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
        # pdf_path 已在上方用于提取首页并核验 paper_title。

        # ✅ 初始化 OpenAI client（加在这里！）
        self._init_client(config)
        print("[INFO] ========== 阶段1: 上传PDF ==========\n")

        file_id = self._upload_pdf(pdf_path, config)

        if not file_id:
            print("[ERROR] ❌ PDF上传失败，无法继续")
            return

        # ===== 1120修改：保存当前有效的file_id =====
        self.current_file_id = file_id
        # ===== 1120修改结束 =====

        # ========== 阶段2：生成Conclusion摘要 ==========
        print("[INFO] ========== 阶段2: 生成Conclusion摘要 ==========\n")

        # ===== 1120修改：传入PDF路径，支持解析失败后重新上传 =====
        conclusion_summary = self._generate_conclusion_summary(
            file_id=self.current_file_id,
            paper_id=paper_id,
            paper_title=paper_title,
            summary_dir=summary_dir,
            config=config,
            pdf_path=pdf_path
        )

        # Conclusion失败时停止，不再继续使用失败的PDF文件
        if not conclusion_summary or not conclusion_summary.strip():
            raise RuntimeError(
                "Conclusion摘要生成失败，停止后续Method摘要生成。"
            )
        # ===== 1120修改结束 =====

        # ========== 阶段3：生成Method摘要 ==========
        print("[INFO] ========== 阶段3: 生成Method摘要 ==========\n")

        # ===== 1120修改：使用当前有效file_id =====
        method_summary = self._generate_method_summary(
            file_id=self.current_file_id,
            paper_id=paper_id,
            paper_title=paper_title,
            summary_dir=summary_dir,
            config=config,
            pdf_path=pdf_path
        )

        if not method_summary or not method_summary.strip():
            raise RuntimeError("Method摘要生成失败，停止后续处理。")
        # ===== 1120修改结束 =====

        # 更新上下文
        context['paper_title'] = paper_title  # 1120修改：固定标题供Step 1使用
        context['conclusion_summary'] = conclusion_summary
        context['method_summary'] = method_summary
        context['base_timestamp'] = base_timestamp
        # ===== 1120修改：保存最后一次成功使用的file_id =====
        context['pdf_file_id'] = self.current_file_id
        context['summary_dir'] = summary_dir

        print(f"\n{'=' * 80}")
        print(f"✅ Step 0 完成: 摘要生成")
        print(f"{'=' * 80}\n")

    # ===== 1120修改：从PDF首页提取文字并由用户核验正式标题 =====
    def _extract_first_page_text(self, pdf_path):
        """
        提取PDF首页文字。
        优先使用PyMuPDF，若未安装或读取失败，则尝试pypdf。
        """
        errors = []

        try:
            import fitz
            with fitz.open(pdf_path) as pdf:
                if len(pdf) == 0:
                    raise ValueError("PDF没有页面")
                first_page_text = pdf[0].get_text("text") or ""
            if first_page_text.strip():
                return first_page_text
            errors.append("PyMuPDF未能从首页提取到文字")
        except Exception as e:
            errors.append(f"PyMuPDF读取失败：{e}")

        try:
            from pypdf import PdfReader
            reader = PdfReader(pdf_path)
            if len(reader.pages) == 0:
                raise ValueError("PDF没有页面")
            first_page_text = reader.pages[0].extract_text() or ""
            if first_page_text.strip():
                return first_page_text
            errors.append("pypdf未能从首页提取到文字")
        except Exception as e:
            errors.append(f"pypdf读取失败：{e}")

        raise RuntimeError(
            "无法从PDF首页提取可核验的文字。"
            "如果该PDF是扫描件，请先进行OCR处理。\n"
            + "\n".join(errors)
        )

    # ===== 1120修改：自动识别PDF首页正式论文标题 =====
    def _extract_and_confirm_paper_title(self, pdf_path):
        """
        自动从PDF首页识别论文标题。
        优先使用经过首页文本核验的PDF元数据；
        否则依据首页文字的位置、字体大小和排版识别。
        不再要求用户手动复制标题。
        """
        import re
        import fitz

        def normalize(text):
            return re.sub(r"[^a-z0-9]", "", (text or "").lower())

        excluded_patterns = [
            r"contents lists available",
            r"journal homepage",
            r"received\b",
            r"accepted\b",
            r"available online",
            r"corresponding author",
            r"e-mail|email",
            r"abstract\b",
            r"keywords?\b",
            r"doi\b",
            r"https?://|www\.",
        ]

        with fitz.open(pdf_path) as pdf:
            if len(pdf) == 0:
                raise RuntimeError("PDF没有页面。")

            page = pdf[0]
            page_text = page.get_text("text") or ""

            if not page_text.strip():
                raise RuntimeError(
                    "PDF首页没有可提取文字，请先进行OCR。"
                )

            # 1. 优先检查PDF元数据标题，并与首页文本核对
            metadata_title = (
                (pdf.metadata or {}).get("title") or ""
            ).strip()
            metadata_norm = normalize(metadata_title)
            page_norm = normalize(page_text)

            if (
                len(metadata_title) >= 15
                and metadata_norm in page_norm
                and not any(
                    re.search(p, metadata_title, re.I)
                    for p in excluded_patterns
                )
            ):
                print(
                    f"[INFO] 自动识别论文标题（PDF元数据）："
                    f"{metadata_title}"
                )
                return metadata_title

            # 2. 根据首页字体大小和位置识别标题
            page_dict = page.get_text("dict")
            page_height = float(page.rect.height)
            lines = []

            for block in page_dict.get("blocks", []):
                if block.get("type") != 0:
                    continue

                for line in block.get("lines", []):
                    spans = [
                        s for s in line.get("spans", [])
                        if (s.get("text") or "").strip()
                    ]

                    if not spans:
                        continue

                    text = "".join(
                        s.get("text", "") for s in spans
                    )
                    text = re.sub(r"\s+", " ", text).strip()

                    bbox = line.get("bbox", (0, 0, 0, 0))
                    y0, y1 = float(bbox[1]), float(bbox[3])

                    # 限定首页上部区域
                    if y0 < page_height * 0.025:
                        continue
                    if y0 > page_height * 0.62:
                        continue

                    if "@" in text or any(
                        re.search(p, text, re.I)
                        for p in excluded_patterns
                    ):
                        continue

                    font_size = max(
                        float(s.get("size", 0)) for s in spans
                    )

                    if font_size <= 0:
                        continue

                    lines.append({
                        "text": text,
                        "y0": y0,
                        "y1": y1,
                        "height": max(1.0, y1 - y0),
                        "font_size": font_size
                    })

            # 用较长文本行确定标题的主要字号
            size_candidates = [
                x for x in lines
                if len(x["text"]) >= 12
                and len(x["text"].split()) >= 2
            ]

            if not size_candidates:
                raise RuntimeError(
                    "无法找到可靠的论文标题候选行。"
                )

            max_size = max(
                x["font_size"] for x in size_candidates
            )
            threshold = max(
                max_size - 1.6,
                max_size * 0.90
            )

            title_lines = sorted(
                [
                    x for x in lines
                    if x["font_size"] >= threshold
                ],
                key=lambda x: x["y0"]
            )

            # 合并多行标题
            groups = []

            for line in title_lines:
                if not groups:
                    groups.append([line])
                    continue

                previous = groups[-1][-1]
                gap = line["y0"] - previous["y1"]

                if gap <= max(14.0, previous["height"] * 1.8):
                    groups[-1].append(line)
                else:
                    groups.append([line])

            candidates = []

            for group in groups:
                title = " ".join(
                    x["text"] for x in group
                )
                title = re.sub(r"\s+", " ", title).strip()

                # 处理换行处断开的连字符
                title = re.sub(
                    r"(?<=\w)-\s+(?=\w)", "-", title
                )

                if len(title) < 18 or len(title.split()) < 3:
                    continue

                candidates.append({
                    "title": title,
                    "font_size": max(
                        x["font_size"] for x in group
                    ),
                    "length": len(title),
                    "y0": min(x["y0"] for x in group)
                })

            if not candidates:
                raise RuntimeError(
                    "读取了PDF首页，但无法可靠识别论文标题。"
                    "为避免错误标题进入知识图谱，已停止处理。"
                )

            candidates.sort(
                key=lambda x: (
                    x["font_size"],
                    min(x["length"], 200),
                    -x["y0"]
                ),
                reverse=True
            )

            paper_title = candidates[0]["title"]

        print(f"\n[INFO] 自动识别论文正式标题：")
        print(paper_title)

        return paper_title

    # ===== 1120修改结束 =====



    def _normalize_summary_title(self, summary_text, paper_title):
        """
        将摘要中的论文标题统一为PDF首页核验后的固定标题。
        删除旧的标题字段，再在摘要首行写入唯一的正式标题。
        """
        import re

        lines = (summary_text or "").splitlines()
        title_line_pattern = re.compile(
            r"^\s*(?:[-*]\s*)?(?:\d+[.)、]\s*)?"
            r"(?:\*\*)?(?:论文题目|论文标题|题目|paper\s*title|title)"
            r"(?:\*\*)?\s*[：:]\s*.*$",
            re.IGNORECASE
        )

        content_lines = [
            line for line in lines
            if not title_line_pattern.match(line)
        ]

        body = "\n".join(content_lines).strip()
        if body:
            return f"论文题目：{paper_title}\n\n{body}"
        return f"论文题目：{paper_title}"

    # ===== 1120修改结束 =====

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

    




    # ===== 1120修改：增加PDF解析失败后的重新上传机制 =====
    def _call_llm_with_file(self, prompt, file_id, config, pdf_path):
        """
        调用LLM API生成摘要。
        1. PDF解析中：等待后重试。
        2. PDF解析失败：重新上传PDF，使用新的file_id重试。
        3. 重新上传后仍解析失败：停止，不无限重试。
        """

        import time

        max_retries = 12
        retry_interval = 10
        max_reuploads = 1
        reupload_count = 0

        while True:
            messages = [
                {'role': 'system', 'content': 'You are a helpful assistant.'},
                {'role': 'system', 'content': f'fileid://{file_id}'},
                {'role': 'user', 'content': prompt}
            ]

            reupload_required = False

            for attempt in range(max_retries + 1):
                start_time = time.perf_counter()

                try:
                    completion = self.client.chat.completions.create(
                        model=config.get('doc_model', 'qwen-doc-turbo'),
                        messages=messages,
                        stream=False
                    )

                except Exception as e:
                    error_message = str(e)
                    error_lower = error_message.lower()

                    # PDF仍在解析：等待后重试当前file_id
                    if 'file parsing in progress' in error_lower:
                        if attempt < max_retries:
                            retry_number = attempt + 1
                            print(
                                f"[WARNING] PDF仍在解析，"
                                f"{retry_interval}秒后重试"
                                f"（{retry_number}/{max_retries}）"
                            )
                            time.sleep(retry_interval)
                            continue

                        raise Exception(
                            f"PDF解析等待超时，已重试{max_retries}次："
                            f"{error_message}"
                        ) from e

                    # PDF解析失败：重新上传，获取新的file_id
                    if 'parsing error' in error_lower:
                        if reupload_count >= max_reuploads:
                            raise Exception(
                                f"PDF重新上传后仍然解析失败，"
                                f"已停止处理。File ID: {file_id}。"
                                f"错误信息：{error_message}"
                            ) from e

                        print(
                            "[WARNING] PDF解析失败，"
                            "准备重新上传PDF并获取新的file_id..."
                        )

                        new_file_id = self._upload_pdf(pdf_path, config)

                        if not new_file_id:
                            raise Exception(
                                "PDF重新上传失败，无法继续生成摘要。"
                            ) from e

                        file_id = new_file_id
                        self.current_file_id = new_file_id
                        reupload_count += 1

                        print(
                            f"[INFO] 已重新上传PDF，"
                            f"新File ID: {new_file_id}"
                        )

                        reupload_required = True
                        break

                    raise Exception(
                        f"LLM调用错误: {error_message}"
                    ) from e

                # 保留原有API耗时与Token监测逻辑
                elapsed = time.perf_counter() - start_time
                tracker = config.get('_api_usage_tracker')

                if tracker is not None:
                    from src.utils.api_usage_tracker import usage_value

                    usage = getattr(completion, 'usage', None)

                    prompt_tokens = usage_value(
                        usage, 'prompt_tokens', 'input_tokens'
                    )
                    completion_tokens = usage_value(
                        usage, 'completion_tokens', 'output_tokens'
                    )
                    total_tokens = usage_value(
                        usage, 'total_tokens'
                    ) or (prompt_tokens + completion_tokens)

                    tracker.record(
                        stage='summarization',
                        model=config.get('doc_model', 'qwen-doc-turbo'),
                        input_tokens=prompt_tokens,
                        output_tokens=completion_tokens,
                        total_tokens=total_tokens,
                        elapsed_seconds=elapsed
                    )

                return completion.choices[0].message.content

            # 使用新file_id重新调用LLM
            if reupload_required:
                continue

            raise RuntimeError("LLM调用异常结束")

    # ===== 1120修改结束 =====

    def _generate_conclusion_summary(self, file_id, paper_id,
                                     paper_title, summary_dir, config, pdf_path):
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
                summary = f.read()

            # ===== 1120修改：即使单个摘要文件已存在，也统一其论文标题 =====
            summary = self._normalize_summary_title(summary, paper_title)
            with open(output_path, 'w', encoding='utf-8') as f:
                f.write(summary)
            # ===== 1120修改结束 =====
            return summary



        # ========== 加载提示词模板并生成prompt ==========
        print("\n[INFO] 加载提示词模板...")
        try:
            prompt_template = self._load_prompt('conclusion_summary_prompt', config)
            # 1120修改：把已核验标题作为固定变量传入摘要提示词
            prompt = prompt_template.replace("{paper_title}", paper_title)
            print("[INFO] ✅ 提示词加载成功")
        except Exception as e:
            print(f"[ERROR] ❌ 加载提示词失败: {str(e)}")
            return ""

        # ========== 调用LLM生成摘要 ==========
        print("[INFO] 使用LLM生成Conclusion摘要...")
        try:
            summary = self._call_llm_with_file(prompt, file_id, config, pdf_path)
            # ===== 1120修改：程序端强制统一摘要标题 =====
            summary = self._normalize_summary_title(summary, paper_title)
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
                                 paper_title, summary_dir, config, pdf_path):
        """
        生成Method摘要
        """
        output_filename = f"{paper_id}_Method_Summary.txt"
        output_path = os.path.join(summary_dir, output_filename)

        # 如果文件已存在，直接读取返回
        if os.path.exists(output_path):
            print(f"[INFO] 文件已存在，跳过生成: {output_filename}\n")
            with open(output_path, 'r', encoding='utf-8') as f:
                summary = f.read()

            # ===== 1120修改：即使单个摘要文件已存在，也统一其论文标题 =====
            summary = self._normalize_summary_title(summary, paper_title)
            with open(output_path, 'w', encoding='utf-8') as f:
                f.write(summary)
            # ===== 1120修改结束 =====
            return summary


        # ========== 加载提示词模板并生成prompt ==========
        print("\n[INFO] 加载提示词模板...")
        try:
            prompt_template = self._load_prompt('method_summary_prompt', config)
            # 1120修改：把已核验标题作为固定变量传入摘要提示词
            prompt = prompt_template.replace("{paper_title}", paper_title)
            print("[INFO] ✅ 提示词加载成功")
        except Exception as e:
            print(f"[ERROR] ❌ 加载提示词失败: {str(e)}")
            return ""

        # ========== 调用LLM生成摘要 ==========
        print("[INFO] 使用LLM生成Method摘要...")
        try:
            summary = self._call_llm_with_file(prompt, file_id, config, pdf_path) # ✅ 改用新方法
            # ===== 1120修改：程序端强制统一摘要标题 =====
            summary = self._normalize_summary_title(summary, paper_title)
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
