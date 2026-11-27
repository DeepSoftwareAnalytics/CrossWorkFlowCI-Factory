"""Keep alternate multi-workflow PRs with traceable CI data available for replacing rejected leads."""
from concurrent.futures import ThreadPoolExecutor
from collect import ROOT,load,select,save,enrich
from finish import finalize
from verify_ground_truth import check
def main():
    wanted={'vimeo__psalm-14487','scala__scala3-27428','OpenAPITools__openapi-generator-25374','vimeo__psalm-14767'}
    rs=[r for r in select(200) if r['id'] in wanted]
    save(ROOT/'alternate-selection.json',rs)
    def collect(r):
        target=ROOT/'tasks'/r['id']
        if not (target/'task.json').is_file():enrich(r)
        finalize(r);truth=check(r)
        print(r['id'],truth['verified_passing_reference_for_selected_workflows'],truth['additional_fault_failures'],truth['any_failure_at_reference'],flush=True)
    with ThreadPoolExecutor(4) as pool:list(pool.map(collect,rs))
if __name__=='__main__':main()
