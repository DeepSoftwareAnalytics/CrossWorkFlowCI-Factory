"""Report current screening and reviewed frozen-image tasks separately from the historical cohort."""
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

from collect import ROOT,load,save
OUT=ROOT/'current-review'

def refresh():
    old=load(OUT/'legacy-review.json')
    discovered=[r for p in (OUT/'discovery').glob('*.json')
                if (r:=load(p)).get('repository') and 'runs_read' in r]
    history=[load(p) for p in (OUT/'history').glob('*.json')]
    # A later policy review may rename an already materialized pair to an existing archive.
    archived_before=set()
    for log in (OUT/'history.log',OUT/'campaign.log'):
        if not log.exists():continue
        for line in log.read_text().splitlines():
            fields=line.split()
            if len(fields)==3 and fields[2]=='new_archive_for_scope_review':
                archived_before.add((fields[0],fields[1]))
    new=[r.copy() for r in history if r['decision']=='new_archive_for_scope_review' or (r['repository'],r['fault'][:9]) in archived_before]
    rows=load(OUT/'archive-review.json')
    by_id={r['id']:r for r in rows}
    for r in new:
        if not r.get('task_id'):
            hits=[x['id'] for x in rows if x['repository']==r['repository'] and x['fault']==r['fault'] and x['success']==r['success']]
            if hits:r['task_id']=hits[0]
        if r.get('task_id') in by_id:r['archive_screen']=by_id[r['task_id']]['status']
    save(OUT/'new-history-archives.json',new)
    # Reviewed reference patches count toward collection. Release verification is tracked separately.
    accepted=OUT/'accepted.json'
    if not accepted.exists():save(accepted,[])
    official=load(accepted)
    accepted_pairs={(r['fault'],r['success']) for r in official}
    waiting=[r for r in old if r['status'] in ('evidence_review','dependency_review') and (r['fault'],r['success']) not in accepted_pairs]
    assert len(official)==len({(r['fault'], r['success']) for r in official})
    counts=dict(updated_at=datetime.now().astimezone().isoformat(timespec='seconds'),legacy=len(old),legacy_unique_success=len(set(r['success'] for r in old)),legacy_outcomes=dict(Counter(r['status'] for r in old)),legacy_remaining_pairs=len(waiting),legacy_remaining_unique_success=len(set(r['success'] for r in waiting)),repositories_sampled=len(set(r['repository'] for r in discovered)),run_records=sum(r['runs_read'] for r in discovered),historical_pairs_examined=len(history),new_archives=len(new),unique_new_success=len(set(r['success'] for r in new)),new_archive_current_screen=dict(Counter(r.get('archive_screen','queued') for r in new)),current_accepted=len(official),target=100)
    save(OUT/'progress.json',counts)
    updated=counts['updated_at']; o=counts['legacy_outcomes']
    decision_rows=[]
    for filename in ('doctrine-image-review.json','jnosql-image-review.json'):
        case=load(OUT/filename)
        decision_rows.append(case['decision'])
    doctrine_status={'excluded_simple':'复核后因难度不足排除。'}.get(decision_rows[0],'待复核。')
    java_status={'accepted':'最小参考补丁通过验收。'}.get(decision_rows[1],'待复核。')
    doc=f"""# 跨工作流 CI 修复任务

更新于 {updated}。当前目标为 100 道较高难度及以上的修复题，按完整故障与修复 SHA 对去重。若失败 workflow 集合不同且各自的修复通过验收，两题可共用同一修复提交。已正式验收 **{len(official)} / 100**。[当前验收清单](collection-100/current-review/accepted.json)

| 旧清单复核 | 数量 |
|---|---:|
| 历史提交对 | {len(old)} |
| 不同成功 SHA | {counts['legacy_unique_success']} |
| 因修复过于简单而移除 | {o.get('excluded_simple',0)} |
| 因修改 workflow 定义而移除 | {o.get('excluded_workflow_change',0)} |
| 因修复提交仍有 workflow 失败而移除 | {o.get('excluded_repair_failure',0)} |
| 历史材料或覆盖尚缺 | {o.get('missing_evidence',0)} |
| 同一失败集合已有更近的祖先，移除旧提交对 | {o.get('excluded_nearer_same_set',0)} |
| 保留复核的提交对 | {len(waiting)} |
| 保留复核的不同成功 SHA | {counts['legacy_remaining_unique_success']} |

逐题记录包含失败与成功 SHA、历史诊断、排除原因和同一成功 SHA 的其他来源。[旧题逐项复核](collection-100/current-review/legacy-review.json) · [上一版任务与历史重放记录](HISTORICAL_TASKS.md)

近期已取样 {counts['repositories_sampled']} 个仓库，核查 {len(history)} 对历史线索，新归档 {len(new)} 对。完成最近祖先检查和获取原始日志后，还需检查补丁复杂度、固定镜像、离线回归与人工复核。[新归档明细](collection-100/current-review/new-history-archives.json) · [实时进度快照](collection-100/current-review/progress.json)

## 固定镜像复核

| 仓库与来源 | 被检查的程序约束 | 验证与验收 |
|---|---|---|
| [DoctrineBundle #2350](https://github.com/doctrine/DoctrineBundle/pull/2350) | DBAL 单独使用时不能启用 ORM。测试夹具和容器构造需要协调，同时 PHPStan 要求移除两处失效抑制。 | 固定镜像下每侧三轮，每轮 11 个 job。故障端 PHPUnit 和 PHPStan 失败，Coding Standards 持续通过。候选最小补丁的 33 个 job 全部通过。{doctrine_status} |
| [JNoSQL #807](https://github.com/eclipse-jnosql/jnosql/pull/807) | 继承判别条件须和用户谓词组合，供按 ID 查询与删除共用。 | JDK 21 和 25 的两条 workflow 在故障端与候选补丁端各重放三轮，12 次结果匹配历史记录。分别撤掉初始化、谓词组合，均重新引发测试失败。{java_status} 两份工作流均保留，无第三份适用工作流。 |

[Doctrine 镜像、必要性对照与运行回执](collection-100/current-review/doctrine-image-review.json) · [JNoSQL 镜像复核与消融证据](collection-100/current-review/jnosql-image-review.json) · [收集与验收规则](collect-crossworkflow-ci/SKILL.md)
"""
    page=ROOT.parent/'ACCEPTED_TASKS.md'
    tmp=page.with_suffix('.md.current.tmp');tmp.write_text(doc);tmp.replace(page)
    return counts
if __name__=='__main__':print(json.dumps(refresh(),ensure_ascii=False))
