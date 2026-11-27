"""Find real, multi-workflow repair histories in query engines, adapters, and language tooling."""
from discover_library_cohort import run_cohort

repositories = """
sqlalchemy/sqlalchemy sqlalchemy/alembic encode/databases tortoise/tortoise-orm
Peewee-ORM/peewee ponyorm/pony ormar-orm/ormar piccolo-orm/piccolo
prisma/prisma drizzle-team/drizzle-orm kysely-org/kysely sequelize/sequelize
typeorm/typeorm knex/knex mikro-orm/mikro-orm PostgREST/postgrest
Diesel-rs/diesel SeaQL/sea-orm launchbadge/sqlx tokio-rs/rust-postgres
jackc/pgx jmoiron/sqlx go-gorm/gorm go-gorm/gen sqlc-dev/sqlc
pressly/goose golang-migrate/migrate xo/xo sqlboiler/sqlboiler
ClickHouse/clickhouse-go ClickHouse/clickhouse-connect duckdb/duckdb-go
redis/redis-py redis/go-redis redis/node-redis redis/jedis
mongodb/mongo-python-driver mongodb/node-mongodb-native mongodb/mongo-go-driver
elastic/elasticsearch-py elastic/go-elasticsearch opensearch-project/opensearch-py
getredash/redash metabase/metabase evidence-dev/evidence cube-js/cube
apache/calcite jOOQ/jOOQ flyway/flyway liquibase/liquibase
ecto-sqlite3/ecto_sqlite3 erlang/rebar3 elixir-nx/explorer elixir-nx/nx
PostgREST/postgrest sqlmesh/sqlmesh sql-formatter-org/sql-formatter dbcli/pgcli
""".split()
aliases={'Peewee-ORM/peewee':'coleifer/peewee','ormar-orm/ormar':'collerek/ormar',
         'sqlmesh/sqlmesh':'TobikoData/sqlmesh','ecto-sqlite3/ecto_sqlite3':'elixir-sqlite/ecto_sqlite3'}
if __name__=='__main__':
    run_cohort(list(dict.fromkeys(aliases.get(r,r) for r in repositories)),'database-tooling')
