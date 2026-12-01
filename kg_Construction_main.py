# construction_main.py
# ═══════════════════════════════════════════════════════════════════════
# ！！！用户只需要修改这一行：指定PDF文件名（放在data/input/papers/目录下）！！！
PDF_FILENAME = "012.pdf"
# ═══════════════════════════════════════════════════════════════════════

import os
import sys
from config import get_config
from src.utils.api_usage_tracker import APIUsageTracker  # 1110修改
from src.KGConstructionSteps.step1_summarization import SummarizationStep
from src.KGConstructionSteps.step2_info_extraction import InfoExtractionStep
from src.KGConstructionSteps.step3_graph_import import GraphImportStep
from src.KGConstructionSteps.step4_knowledge_fusion import KnowledgeFusionStep


def run_pipeline(pdf_path: str, config: dict):
    """运行完整流水线"""
    paper_id = os.path.splitext(os.path.basename(pdf_path))[0]
    # 1110修改：初始化本篇论文的API统计器
    tracker = APIUsageTracker(
        paper_id=paper_id,
        output_dir=os.path.join(config['output_dir'], 'api_usage'),
        pricing=config.get('api_pricing', {})
    )
    config['_api_usage_tracker'] = tracker
    config['_paper_id'] = paper_id
    pipeline_processing_seconds = 0.0  # 1110修改：不包含人工等待时间

    context = {
        'paper_id': paper_id,
        'pdf_path': pdf_path,
        'config': config
    }

    steps = [
        SummarizationStep(),
        InfoExtractionStep(),
        GraphImportStep(),
        KnowledgeFusionStep()
    ]
    print(f"执行步骤: {steps[0].get_step_name()}")  # Step 0: 摘要生成
    import time  # 1110修改
    _t = time.perf_counter()
    steps[0].execute(context, config)
    pipeline_processing_seconds += time.perf_counter() - _t  # 1110修改
    # 执行第一步：信息提取
    print(f"执行步骤: {steps[1].get_step_name()}")
    _t = time.perf_counter()  # 1110修改
    steps[1].execute(context, config)
    pipeline_processing_seconds += time.perf_counter() - _t  # 1110修改
    
    # 暂停点：等待用户检查和修改
    print("\n" + "="*70)
    print("⏸️  第一步「信息提取」已完成！")
    print("="*70)
    print(f"📁 请检查提取结果文件（位置在输出目录中）")
    print(f"✏️  如需修改，请手动编辑提取结果文件")
    print(f"✅ 确认无误后，按 [回车键] 继续执行后续步骤（图谱入库 + 知识融合）")
    print(f"❌ 如需退出，按 [Ctrl+C]")
    print("="*70)
    
    try:
        input("\n👉 按回车键继续...")
    except KeyboardInterrupt:
        print("\n\n⚠️  用户中断，程序退出")
        sys.exit(0)
    
    # 继续执行后续步骤
    print("\n" + "="*70)
    print("▶️  继续执行后续步骤...")
    print("="*70 + "\n")
    
    for step in steps[2:]:
        print(f"执行步骤: {step.get_step_name()}")
        _t = time.perf_counter()  # 1110修改
        step.execute(context, config)
        pipeline_processing_seconds += time.perf_counter() - _t  # 1110修改

    # 1110修改：保存本篇论文的API明细和汇总统计
    tracker.save(pipeline_seconds=pipeline_processing_seconds)

    return {'status': 'success', 'paper_id': paper_id}


if __name__ == "__main__":
    config = get_config()
    pdf_path = os.path.join(config['input_dir'], PDF_FILENAME)

    # 检查文件是否存在
    if not os.path.exists(pdf_path):
        print(f"错误：PDF文件不存在 - {pdf_path}")
        print(f"请将PDF文件放在: {config['input_dir']}")
        sys.exit(1)

    # 确保所有输出目录存在
    for dir_path in config['ensure_dirs']:
        os.makedirs(dir_path, exist_ok=True)

    # 运行流水线
    try:
        result = run_pipeline(pdf_path, config)
        print(f"\n✅ 执行完成: {result['paper_id']}")
    except Exception as e:
        print(f"\n❌ 执行失败: {e}")
        sys.exit(1)
