"""Explore additional libraries using the collection's shared GitHub quota and weekly cache."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from current_discovery import OUT, discover
from current_network import session
from collect import load, save
from audit import api

repositories = """
pytest-dev/pluggy pytest-dev/pytest-cov pytest-dev/pytest-xdist agronholm/anyio
encode/httpx aio-libs/yarl aio-libs/multidict aio-libs/aiohttp msgspec-rs/msgspec
pallets/click pallets/werkzeug pallets/jinja marshmallow-code/marshmallow
cattrs/cattrs python-hyper/h11 pydantic/pydantic-core pydantic/pydantic-settings
pydantic/annotated-types pypa/build pypa/packaging pypa/installer pypa/wheel
phpDocumentor/ReflectionDocBlock doctrine/collections doctrine/persistence doctrine/lexer
guzzle/psr7 thephpleague/flysystem thephpleague/commonmark symfony/ux
pelletier/go-toml go-yaml/yaml spf13/cobra spf13/viper mitchellh/mapstructure
stretchr/testify go-logr/logr BurntSushi/toml go-chi/chi gorilla/websocket
dry-rb/dry-schema dry-rb/dry-validation dry-rb/dry-struct ruby/json ruby/date
ruby/csv ruby/bigdecimal ruby/psych rack/rack rack/rack-test rspec/rspec
dtolnay/syn dtolnay/quote rust-itertools/itertools indexmap-rs/indexmap
apache/commons-csv junit-team/junit-framework mockito/mockito
""".split()
out=OUT.parent/'library-discovery'
out.mkdir(exist_ok=True)
def inspect(repo):
    path=out/(repo.replace('/','__')+'.json')
    if path.exists():return load(path)
    meta=api('repos/'+repo)
    if not meta or 'id' not in meta:
        print('no metadata',repo,flush=True)
        return {}
    info=dict(repo=meta['full_name'],stars=meta['stargazers_count'],archived=meta['archived'],pushed_at=meta['pushed_at'])
    save(path,info)
    return info

def main():
    now=datetime.now(timezone.utc)
    eligible=[]
    for start in range(0,len(repositories),6):
        with session(),ThreadPoolExecutor(4) as pool:
            for row in pool.map(inspect,repositories[start:start+6]):
                if row and row['stars']>100 and not row['archived'] and datetime.fromisoformat(row['pushed_at'].replace('Z','+00:00'))>=now-timedelta(days=90):
                    eligible.append(row['repo'])
    # Fixed complete calendar weeks are shared with the existing discovery job.
    sunday=now.date()-timedelta(days=now.weekday()+1)
    for offset in range(4):
        end=datetime.combine(sunday-timedelta(weeks=offset),datetime.min.time(),tzinfo=timezone.utc)
        days=(end-timedelta(days=6)).date().isoformat()+'..'+end.date().isoformat()
        todo=[repo for repo in eligible if not (OUT/(repo.replace('/','__')+'-'+days+'.json')).exists()]
        for start in range(0,len(todo),4):
            with session(),ThreadPoolExecutor(4,thread_name_prefix='probe_remote') as pool:
                list(pool.map(lambda repo:discover(repo,end,2),todo[start:start+4]))
    print('completed four windows for',len(eligible),'eligible repositories',flush=True)
if __name__=='__main__':main()
