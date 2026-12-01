# Pipeline/query.py
import os
import time
from datetime import datetime
from src.KGApplicationSteps.step1_keyword_matching import KeywordMatchingStep
from src.KGApplicationSteps.step2_path_generation import PathGenerationStep
from src.KGApplicationSteps.step3_path_execution import PathExecutionStep
from src.KGApplicationSteps.step4_summary_generation import SummaryGenerationStep
from config import get_config
from src.utils.api_usage_tracker import APIUsageTracker
from collections import defaultdict  # <--- 🔥 加上这一行
import builtins
import json
import tracemalloc
import csv
import statistics
try:
    import psutil
except ImportError:
    psutil = None


def _memory_snapshot():
    """记录当前 Python 堆内存及当前进程 RSS；RSS 不包含 Neo4j/PostGIS 服务端。"""
    snapshot = {
        "python_current_mb": None,
        "python_peak_mb_since_test_start": None,
        "process_rss_mb": None,
    }
    if tracemalloc.is_tracing():
        current_bytes, peak_bytes = tracemalloc.get_traced_memory()
        snapshot["python_current_mb"] = round(current_bytes / (1024 ** 2), 3)
        snapshot["python_peak_mb_since_test_start"] = round(peak_bytes / (1024 ** 2), 3)
    if psutil is not None:
        try:
            rss_bytes = psutil.Process(os.getpid()).memory_info().rss
            snapshot["process_rss_mb"] = round(rss_bytes / (1024 ** 2), 3)
        except Exception:
            pass
    return snapshot


def _call_with_input_timing(func, timing_record):
    """仅在指定阶段临时监测 input() 等待时间，不改变原有输入内容和顺序。"""
    original_input = builtins.input

    def timed_input(prompt=""):
        timing_record["prompt_count"] = timing_record.get("prompt_count", 0) + 1
        started = time.perf_counter()
        try:
            return original_input(prompt)
        finally:
            timing_record["wait_seconds"] = (
                timing_record.get("wait_seconds", 0.0)
                + time.perf_counter() - started
            )

    builtins.input = timed_input
    try:
        return func()
    finally:
        builtins.input = original_input


def _save_performance_report(performance):
    """保存与本次 Application 运行对应的性能报告。"""
    output_dir = "output"
    os.makedirs(output_dir, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    json_path = os.path.join(output_dir, f"cag_application_performance_{timestamp}.json")
    csv_path = os.path.join(output_dir, f"cag_application_path_details_{timestamp}.csv")

    performance["report_generated_at"] = datetime.now().isoformat(timespec="seconds")

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(performance, f, ensure_ascii=False, indent=2, default=str)

    path_rows = []
    for node_run in performance.get("node_runs", []):
        for detail in node_run.get("path_details", []):
            path_rows.append({
                "node_name": node_run.get("node_name"),
                "path_id": detail.get("path_id"),
                "status": detail.get("status"),
                "execution_seconds": detail.get("execution_seconds"),
                "function_count": detail.get("function_count"),
                "function_success_count": detail.get("function_success_count"),
                "function_error_count": detail.get("function_error_count"),
                "function_skipped_count": detail.get("function_skipped_count"),
                "error": detail.get("error", ""),
            })

    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        fieldnames = [
            "node_name", "path_id", "status", "execution_seconds",
            "function_count", "function_success_count",
            "function_error_count", "function_skipped_count", "error"
        ]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(path_rows)

    print("\n" + "=" * 60)
    print("本次 Application 性能监测报告已保存：")
    print(f"JSON：{os.path.abspath(json_path)}")
    print(f"CSV ：{os.path.abspath(csv_path)}")
    print("=" * 60)
    return json_path, csv_path



# ===== 1120修改 开始：汇总本次Application的API Token与费用 =====
# ===== 1120修改：统一采用人民币统计API费用 =====
def _build_api_usage_summary(tracker):
    """按本次运行汇总成功API调用的Token和人民币费用。"""
    records = list(getattr(tracker, "records", []) or []) if tracker is not None else []
    by_stage = {}
    total_input = total_output = total_tokens = 0
    total_cost_cny = 0.0
    unpriced_calls = 0

    for record in records:
        stage = record.get("stage", "unknown")
        model = record.get("model", "unknown")
        key = f"{stage} | {model}"

        item = by_stage.setdefault(key, {
            "stage": stage,
            "model": model,
            "api_calls": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "estimated_cost_cny": 0.0
        })

        item["api_calls"] += 1
        item["input_tokens"] += int(record.get("input_tokens") or 0)
        item["output_tokens"] += int(record.get("output_tokens") or 0)
        item["total_tokens"] += int(record.get("total_tokens") or 0)

        total_input += int(record.get("input_tokens") or 0)
        total_output += int(record.get("output_tokens") or 0)
        total_tokens += int(record.get("total_tokens") or 0)

        currency = record.get("currency") or ""
        cost = record.get("estimated_cost", "")

        if currency == "CNY" and cost not in ("", None):
            cost_value = float(cost)
            total_cost_cny += cost_value
            item["estimated_cost_cny"] += cost_value
        else:
            unpriced_calls += 1

    for item in by_stage.values():
        item["estimated_cost_cny"] = round(
            item["estimated_cost_cny"], 8
        )

    return {
        "recorded_successful_api_calls": len(records),
        "total_input_tokens": total_input,
        "total_output_tokens": total_output,
        "total_tokens": total_tokens,
        "estimated_cost_cny": round(total_cost_cny, 8),
        "calls_without_price": unpriced_calls,
        "by_stage_and_model": list(by_stage.values()),
        "detail_csv": getattr(tracker, "detail_path", None),
        "summary_csv": getattr(tracker, "summary_path", None),
        "note": "仅统计成功响应且返回usage信息的API调用；所有费用统一以人民币（CNY）估算。"
    }
# ===== 1120修改结束 =====


def _finalize_api_usage(tracker, performance, pipeline_seconds):
    """将API统计写入Application性能JSON，并调用复用的Tracker保存CSV。"""
    if tracker is None:
        performance["api_usage"] = {"enabled": False}
        return
    performance["api_usage"] = _build_api_usage_summary(tracker)
    tracker.save(pipeline_seconds=pipeline_seconds)
# ===== 1120修改 结束 =====


def _summarize_function_logs(log_entries):
    """汇总最新版 PathExecutionStep 写入 execution_log 的函数级状态。"""
    statuses = [entry.get("status") for entry in log_entries]
    return {
        "function_count": len(log_entries),
        "function_success_count": sum(s == "success" for s in statuses),
        "function_error_count": sum(s == "error" for s in statuses),
        "function_skipped_count": sum(s == "skipped_by_user_input" for s in statuses),
        "functions": [entry.get("function") for entry in log_entries if entry.get("function")],
    }


def main():
    """查询流水线主入口：正常执行结果 + CAG性能监测。"""
    if not tracemalloc.is_tracing():
        tracemalloc.start()
    application_start = time.perf_counter()
    performance = {
        "run_started_at": datetime.now().isoformat(timespec="seconds"),
        "user_query": None,
        "monitoring_scope": "Application实际运行流程；参数收集、路径生成、路径执行及汇总均在原流程中计时",
        "stages": {},
        "node_runs": [],
        "memory_checkpoints": {"application_start": _memory_snapshot()},
        "notes": [
            "用户输入等待时间与程序处理时间分开统计。",
            "Python堆内存由tracemalloc统计；RSS为当前Python进程内存，不包含Neo4j/PostGIS服务端。",
            "1120修改：统计Step1关键词识别、Embedding和Step4摘要生成的API Token及费用；费用依据config.api_pricing，数据库服务端资源仍不在本监测范围。",
        ]
    }
    
    # ！！！用户只需要修改这一行：输入查询问题 ！！！
    # USER_QUERY = "TOPCon组件的功率有多大？"在江苏省开发屋顶光伏，最佳安装倾角是多少度？
    # USER_QUERY = "江苏省总的屋顶面积是5634.6平方公里，其中能装光伏的比例是58.8%。用的组件效率12.9%，长宽分别是1.956m和0.992m，功率250W。想了解一下，按这个参数，全省屋顶光伏的总装机容量和年发电潜力大概是多少？"
    # USER_QUERY = "广州市能用于安装光伏的屋顶面积是391.7平方公里。我们选的是JAP72S10-330/SC组件，峰值功率是330Wp，效率16.4%，光伏板长宽分别是2015mm和996mm。如果全市都铺满，经济效益大概能有多少？"
    # USER_QUERY = "龙湖区的屋顶可用面积是12.7平方公里。我们打算用540W的组件，效率20.9%，光伏组件长2278mm, 宽1134mm。能不能帮算一下，全区屋顶光伏的总装机容量和年发电量大概是多少？"
    # USER_QUERY = "汉阳区可用的屋顶面积是6.88平方公里。我想知道，如果全装上光伏，装机容量能有多大？每年能发多少电？"
    USER_QUERY = "上海市总屋顶面积有605平方公里，假设实际能装光伏的比例是35%。如果用的组件效率20%，每平米功率200W，每年能发多少度电？"
    # USER_QUERY = "南京市屋顶总面积是330.36平方公里，假设利用率是1。使用额定功率为200瓦每平方米的光伏组件，效率20%。如果全市屋顶都装这种组件，总装机容量和年发电量大概能到多少？"
    # USER_QUERY = "南京市可安装光伏板面积是99.9平方公里。光伏组件尺寸为2278mm×1134mm,效率为21.3%，峰值功率是550W。如果全市屋顶都装这种组件，总装机容量和年发电量大概能到多少？"
    # USER_QUERY = "上海屋顶面积为224平方千米，假设在上海的建筑上开展屋顶光伏，组件转换效率为0.20，组件长宽为1.95米和1.0米，额定功率为390W，经济可行性如何？"
    # USER_QUERY = "在上海开发屋顶光伏是否具备经济可行性？"
    performance["user_query"] = USER_QUERY
    # USER_QUERY = "假设在深圳开发屋顶光伏，估计年发电量有多大？"
    # USER_QUERY = "上海某工厂屋顶计划安装装机容量6MW的光伏，减碳潜力有多大？"
    print("=" * 60)
    print("📋 Knowledge Graph-based retrieval-augmented generation pipeline")
    print("=" * 60)
    
    # 确保输出目录存在
    os.makedirs("output", exist_ok=True)
    # 获取配置
    config_start = time.perf_counter()
    config = get_config()
    performance["stages"]["configuration_seconds"] = round(time.perf_counter() - config_start, 6)

    # ===== 1120修改 开始：Application复用知识图谱构建阶段的APIUsageTracker =====
    api_usage_tracker = APIUsageTracker(
        paper_id="CAG_Application",
        output_dir=os.path.join(config.get("output_dir", "output"), "api_usage"),
        pricing=config.get("api_pricing", {})
    )
    # 通过config传递给Step1和Step4；Step1再传给EmbeddingManager。
    config["_api_usage_tracker"] = api_usage_tracker
    # ===== 1120修改 结束 =====
    # 初始化上下文365
    context = {
        'user_query': USER_QUERY,
        'config': config,
        'current_step': None,
        'start_node_id': None,
        'computer_path_file': 'output/path_result.json',
        'user_process_file': 'output/process_description.txt',
        'all_matches': [],  # 存储所有匹配节点
        'tried_nodes': set(),  # 记录已经尝试过的节点
        'user_input_cache': {},  # 🔥 新增：跨路径共享的用户输入缓存
        'condition_keywords': [],  # 🔥 新增：条件关键词
        'region_mapper_path':"data/basic/行政区划.xlsx",
        'execution_log': [],
    }

    # 执行步骤
    steps = [
        KeywordMatchingStep(),
        PathGenerationStep(),
        PathExecutionStep(),
        SummaryGenerationStep(),
    ]
    # 第一步：关键词匹配（只执行一次）
    try:
        print("=" * 50)
        print(f"🎯 Executing step: {steps[0].get_step_name()}")
        print("=" * 50)
        keyword_start = time.perf_counter()
        steps[0].execute(context)
        performance["stages"]["keyword_matching_seconds"] = round(time.perf_counter() - keyword_start, 6)
        performance["memory_checkpoints"]["after_keyword_matching"] = _memory_snapshot()
    except Exception as e:
        print(f"❌ {steps[0].get_step_name()} 失败: {str(e)}")
        print(f"💥 查询中断!")
        performance["total_elapsed_seconds_including_user_input"] = round(time.perf_counter() - application_start, 6)
        performance["memory_checkpoints"]["application_end"] = _memory_snapshot()
        # ===== 1120修改：即使Step1失败，也保存此前已经发生的API调用记录 =====
        _finalize_api_usage(
            api_usage_tracker, performance,
            max(0.0, time.perf_counter() - application_start
                - performance.get("stages", {}).get("target_confirmation_wait_seconds", 0.0))
        )
        _save_performance_report(performance)
        return

    # 循环尝试不同的起始节点
    all_matches = context.get('all_matches', [])
    if not all_matches:
        print("❌ 没有找到匹配的起始节点")
        performance["total_elapsed_seconds_including_user_input"] = round(time.perf_counter() - application_start, 6)
        performance["memory_checkpoints"]["application_end"] = _memory_snapshot()
        # ===== 1120修改：无匹配节点时同样保存Step1 API统计 =====
        _finalize_api_usage(
            api_usage_tracker, performance,
            max(0.0, time.perf_counter() - application_start
                - performance.get("stages", {}).get("target_confirmation_wait_seconds", 0.0))
        )
        _save_performance_report(performance)
        return

    for match in all_matches:
        node_id = match["parameter_id"]
        node_name = match["parameter_name"]
        node_description = match.get("parameter_description", "无描述")
        similarity_score = match.get("similarity_score", 0)

        # 如果已经尝试过这个节点，跳过
        if node_id in context.get('tried_nodes', set()):
            continue

        # 显示节点信息并请求用户确认
        print(f"🔍 目标关键词匹配到节点: {node_name}")
        # print(f"📝 节点描述: {node_description}")
        # print(f"🎯 相似度得分: {similarity_score:.4f}")

        confirm_input_start = time.perf_counter()
        user_confirm = input("❓ Is this the target parameter you wish to query? (yes/no): ").strip().lower()
        confirm_wait = time.perf_counter() - confirm_input_start
        performance["stages"]["target_confirmation_wait_seconds"] = round(
            performance["stages"].get("target_confirmation_wait_seconds", 0.0) + confirm_wait, 6
        )

        if user_confirm not in ['yes', 'y']:
            # print(f"⏭️  跳过节点: {node_name}")
            context['tried_nodes'].add(node_id)
            continue

        # print(f"✅ 确认节点正确，开始执行...")

        # ===== 20260217修改 开始 =====
        context['execution_log'] = []  # 每个节点重新开始记录
        confirmed_node_name = node_name
        confirmed_node_score = similarity_score
        # ===== 20260217修改 结束 =====


        try:
            # 设置当前尝试的节点
            context['start_node_id'] = node_id
            context['tried_nodes'].add(node_id)
            node_performance = {
                'node_id': node_id,
                'node_name': node_name,
                'similarity_score': similarity_score,
                'path_details': [],
                'memory_checkpoints': {}
            }
            node_start_time = time.perf_counter()
            node_performance['memory_checkpoints']['before_path_generation'] = _memory_snapshot()

            # ========== 步骤2-3：生成所有路径 ==========
            print("=" * 50)
            print(f"🎯 执行步骤: {steps[1].get_step_name()}")
            print("=" * 50)
            path_generation_start = time.perf_counter()
            steps[1].execute(context)
            node_performance["path_generation_seconds"] = round(time.perf_counter() - path_generation_start, 6)
            node_performance["memory_checkpoints"]["after_path_generation"] = _memory_snapshot()

            # ========== 步骤3：遍历所有路径 ==========
            all_paths = context.get('computer_path_result', {}).get('paths', [])

            if not all_paths:
                raise Exception("该节点没有生成任何路径")
            node_performance["generated_path_count"] = len(all_paths)

            # ===== 1113修改：执行路径之前，统一收集全部路径的用户输入 =====
            parameter_input_timing = {"prompt_count": 0, "wait_seconds": 0.0}
            parameter_collection_start = time.perf_counter()
            _call_with_input_timing(
                lambda: steps[2].collect_all_paths_user_inputs(context, all_paths),
                parameter_input_timing
            )
            parameter_collection_elapsed = time.perf_counter() - parameter_collection_start
            node_performance["parameter_collection"] = {
                "elapsed_seconds_including_input": round(parameter_collection_elapsed, 6),
                "input_wait_seconds": round(parameter_input_timing["wait_seconds"], 6),
                "processing_seconds_excluding_input": round(max(0.0, parameter_collection_elapsed - parameter_input_timing["wait_seconds"]), 6),
                "input_prompt_count": parameter_input_timing["prompt_count"],
                "cached_parameter_count_after_collection": len(context.get("user_input_cache", {})),
            }
            node_performance["memory_checkpoints"]["after_parameter_collection"] = _memory_snapshot()

            print(f"\n📊 Node {node_name} has a total of {len(all_paths)} paths; beginning to attempt each one sequentially...")

            # 🔥 记录成功和失败的路径
            successful_paths = []
            failed_paths = []
            skipped_paths = []  # 🔥 新增一个独立列表存跳过的路径
            path_times = {}

            path_execution_start = time.perf_counter()
            if len(all_paths) > 0:
                for path_item in all_paths:
                    path_index = path_item.get('path_id') if isinstance(path_item, dict) else path_item
                    path_start_time = time.perf_counter()
                    path_detail = {
                        "path_id": path_index,
                        "status": "failed",
                        "error": "",
                    }
                    log_start_index = len(context.get('execution_log', []))

                    try:
                        context['current_path_index'] = path_index
                        steps[2].execute(context)

                        if 'execution_result' in context:
                            exec_result = context['execution_result']

                            if exec_result.get('status') == 'skipped':
                                skipped_paths.append(path_index)
                                path_detail["status"] = "skipped"
                                path_detail["skip_reason"] = exec_result.get("reason", "")
                                path_times[path_index] = time.perf_counter() - path_start_time
                                path_detail["execution_seconds"] = round(path_times[path_index], 6)
                                path_logs = context.get('execution_log', [])[log_start_index:]
                                path_detail.update(_summarize_function_logs(path_logs))
                                path_detail["memory_after_path"] = _memory_snapshot()
                                node_performance["path_details"].append(path_detail)
                                continue

                            path_result = exec_result.get('result')
                            if path_result is not None:
                                successful_paths.append(path_index)
                                path_detail["status"] = "success"
                            else:
                                print(f"  ⚠️ 路径 {path_index} 没有返回计算结果")
                                failed_paths.append(path_index)
                                path_detail["error"] = "路径未返回计算结果"
                        else:
                            failed_paths.append(path_index)
                            path_detail["error"] = "执行后 context 中不存在 execution_result"

                    except Exception as e:
                        path_error = str(e)
                        print(f"❌ 路径 {path_index} 执行失败: {path_error}")
                        failed_paths.append(path_index)
                        path_detail["error"] = path_error

                    path_elapsed = time.perf_counter() - path_start_time
                    path_times[path_index] = path_elapsed
                    path_detail["execution_seconds"] = round(path_elapsed, 6)
                    path_logs = context.get('execution_log', [])[log_start_index:]
                    path_detail.update(_summarize_function_logs(path_logs))
                    path_detail["memory_after_path"] = _memory_snapshot()
                    node_performance["path_details"].append(path_detail)

            node_performance["path_execution_total_seconds"] = round(time.perf_counter() - path_execution_start, 6)
            node_performance["path_execution_success_count"] = len(successful_paths)
            node_performance["path_execution_skipped_count"] = len(skipped_paths)
            node_performance["path_execution_failed_count"] = len(failed_paths)
            node_performance["memory_checkpoints"]["after_all_path_execution"] = _memory_snapshot()

            # 🔥 所有路径尝试完毕，汇总结果
            print(f"\n{'=' * 60}")
            print(f"📊 节点 {node_name} 所有路径尝试完毕:")
            print(f"   ✅ 成功: {len(successful_paths)} 条路径 {successful_paths}")
            print(f"   ⏭️ 跳过: {len(skipped_paths)} 条路径 {skipped_paths}")
            print(f"   ❌ 失败: {len(failed_paths)} 条路径 {failed_paths}")
            print(f"{'=' * 60}")

            # 🔥 新增：高精度路径优先过滤逻辑
            # 🔥 改进方案：全路径特征扫描
            PRECISION_RULES = {
                # 1. 装机容量：安装面积优于可用面积
                # 'calculate_installed_capacity_from_installable_area': 'calculate_installed_capacity_from_usable_area',

                # 2. 年发电量：安装面积优于可用面积
                # 'calculate_annual_electricity_generation_from_installable_area': 'calculate_annual_electricity_generation_from_usable_area',

                # 3. 组件面积：物理尺寸优于功率效率转换 (新加)
                'calculate_single_pv_module_area_from_dimensions': 'calculate_single_pv_module_area_from_efficiency'
            }

            # 1. 扫描所有成功路径包含的函数集合
            path_to_funcs = defaultdict(set)
            for entry in context.get('execution_log', []):
                if entry['status'] == 'success' and entry['path_index'] in successful_paths:
                    path_to_funcs[entry['path_index']].add(entry['function'])

            # 2. 识别哪些高精度函数被激活了
            active_high_prec_funcs = set()
            for funcs in path_to_funcs.values():
                for f in funcs:
                    if f in PRECISION_RULES:
                        active_high_prec_funcs.add(f)

            # 3. 确定需要屏蔽的低精度函数名单
            blacklisted_low_funcs = {PRECISION_RULES[f] for f in active_high_prec_funcs}

            # 4. 找出包含黑名单函数的路径 ID
            masked_path_ids = set()
            for p_idx, funcs in path_to_funcs.items():
                # 如果这条路径里包含任何一个被“通缉”的低精度函数，拉黑它
                if not funcs.isdisjoint(blacklisted_low_funcs):
                    masked_path_ids.add(p_idx)

            context['masked_path_ids'] = list(masked_path_ids)
            if masked_path_ids:
                print(f"  🎯 检测到高精度路径，已自动精简输出 (屏蔽低精度路径: {list(masked_path_ids)})")

            if successful_paths:
                # 将汇总所需数据写入context
                context['successful_paths'] = successful_paths
                context['failed_paths'] = failed_paths
                context['path_times'] = path_times
                context['confirmed_node_name'] = confirmed_node_name
                context['confirmed_node_score'] = confirmed_node_score
                print("=" * 50)
                print(f"🎯 执行步骤: {steps[3].get_step_name()}")
                print("=" * 50)
                summary_start = time.perf_counter()
                steps[3].execute(context)
                node_performance["summary_generation_seconds"] = round(time.perf_counter() - summary_start, 6)
                node_performance["memory_checkpoints"]["after_summary_generation"] = _memory_snapshot()
                # print(f"✅ {steps[3].get_step_name()} 完成")
            else:
                raise Exception(f"节点 {node_name} 的所有 {len(all_paths)} 条路径均执行失败")
            node_performance["node_elapsed_seconds_including_parameter_input"] = round(time.perf_counter() - node_start_time, 6)
            parameter_stats = node_performance.get("parameter_collection", {})
            node_performance["cag_elapsed_seconds_including_parameter_input"] = round(
                node_performance.get("path_generation_seconds", 0.0)
                + parameter_stats.get("elapsed_seconds_including_input", 0.0)
                + node_performance.get("path_execution_total_seconds", 0.0)
                + node_performance.get("summary_generation_seconds", 0.0), 6
            )
            node_performance["cag_processing_seconds_excluding_parameter_input"] = round(
                node_performance.get("path_generation_seconds", 0.0)
                + parameter_stats.get("processing_seconds_excluding_input", 0.0)
                + node_performance.get("path_execution_total_seconds", 0.0)
                + node_performance.get("summary_generation_seconds", 0.0), 6
            )
            node_performance["memory_checkpoints"]["after_node_run"] = _memory_snapshot()
            performance["node_runs"].append(node_performance)
            # 继续下一个节点
            continue

        except Exception as e:
            if "node_performance" in locals() and node_performance not in performance["node_runs"]:
                node_performance["node_error"] = str(e)
                node_performance["node_elapsed_seconds_including_parameter_input"] = round(time.perf_counter() - node_start_time, 6) if "node_start_time" in locals() else None
                parameter_stats = node_performance.get("parameter_collection", {})
                node_performance["cag_elapsed_seconds_including_parameter_input"] = round(
                    node_performance.get("path_generation_seconds", 0.0)
                    + parameter_stats.get("elapsed_seconds_including_input", 0.0)
                    + node_performance.get("path_execution_total_seconds", 0.0)
                    + node_performance.get("summary_generation_seconds", 0.0), 6
                )
                node_performance["cag_processing_seconds_excluding_parameter_input"] = round(
                    node_performance.get("path_generation_seconds", 0.0)
                    + parameter_stats.get("processing_seconds_excluding_input", 0.0)
                    + node_performance.get("path_execution_total_seconds", 0.0)
                    + node_performance.get("summary_generation_seconds", 0.0), 6
                )
                node_performance["memory_checkpoints"]["after_node_run"] = _memory_snapshot()
                performance["node_runs"].append(node_performance)
            print(f"❌ 节点 {node_name} 执行失败: {str(e)}")
            print("🔄 尝试下一个节点...")
            continue

    # 所有节点尝试结束：保存本次真实 Application 运行的性能报告
    performance["total_elapsed_seconds_including_user_input"] = round(time.perf_counter() - application_start, 6)
    parameter_wait_total = sum(
        run.get("parameter_collection", {}).get("input_wait_seconds", 0.0)
        for run in performance.get("node_runs", [])
    )
    target_confirm_wait = performance.get("stages", {}).get("target_confirmation_wait_seconds", 0.0)
    performance["total_user_input_wait_seconds_measured"] = round(parameter_wait_total + target_confirm_wait, 6)
    performance["total_elapsed_seconds_excluding_measured_input_wait"] = round(
        max(0.0, performance["total_elapsed_seconds_including_user_input"] - performance["total_user_input_wait_seconds_measured"]), 6
    )
    performance["memory_checkpoints"]["application_end"] = _memory_snapshot()

    # 汇总所有已执行路径的数量、耗时分布和函数调用统计
    all_path_details = [
        detail
        for node_run in performance.get("node_runs", [])
        for detail in node_run.get("path_details", [])
    ]
    path_times_all = [
        detail.get("execution_seconds")
        for detail in all_path_details
        if isinstance(detail.get("execution_seconds"), (int, float))
    ]
    performance["aggregate"] = {
        "generated_path_count": sum(node_run.get("generated_path_count", 0) for node_run in performance.get("node_runs", [])),
        "executed_path_count": len(all_path_details),
        "path_success_count": sum(detail.get("status") == "success" for detail in all_path_details),
        "path_skipped_count": sum(detail.get("status") == "skipped" for detail in all_path_details),
        "path_failed_count": sum(detail.get("status") == "failed" for detail in all_path_details),
        "path_execution_time_sum_seconds": round(sum(path_times_all), 6),
        "path_execution_time_mean_seconds": round(statistics.mean(path_times_all), 6) if path_times_all else None,
        "path_execution_time_median_seconds": round(statistics.median(path_times_all), 6) if path_times_all else None,
        "path_execution_time_min_seconds": round(min(path_times_all), 6) if path_times_all else None,
        "path_execution_time_max_seconds": round(max(path_times_all), 6) if path_times_all else None,
        "function_call_count": sum(detail.get("function_count", 0) for detail in all_path_details),
        "function_success_count": sum(detail.get("function_success_count", 0) for detail in all_path_details),
        "function_error_count": sum(detail.get("function_error_count", 0) for detail in all_path_details),
        "function_skipped_count": sum(detail.get("function_skipped_count", 0) for detail in all_path_details),
    }
    # ===== 1120修改 开始：汇总本次Application全部API调用Token与费用 =====
    _finalize_api_usage(
        api_usage_tracker,
        performance,
        performance["total_elapsed_seconds_excluding_measured_input_wait"]
    )
    # ===== 1120修改 结束 =====
    _save_performance_report(performance)
    # 所有节点尝试失败的情况
    print(f"\n{'=' * 60}")

if __name__ == "__main__":
    main()