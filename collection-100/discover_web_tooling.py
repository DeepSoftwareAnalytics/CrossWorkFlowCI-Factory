"""Search PHP and frontend tooling repositories with downstream, build, and test workflows."""
from discover_library_cohort import run_cohort

repositories = """
PHP-CS-Fixer/PHP-CS-Fixer PHPCSStandards/PHP_CodeSniffer phpstan/phpdoc-parser
vimeo/psalm doctrine/dbal doctrine/migrations doctrine/collections doctrine/DoctrineBundle
thephpleague/flysystem thephpleague/commonmark guzzle/guzzle symfony/ux twigphp/Twig
pestphp/pest pestphp/pest-plugin-laravel phpDocumentor/phpDocumentor
livewire/livewire filamentphp/filament laravel/pint laravel/sail
postcss/postcss autoprefixer/autoprefixer postcss/postcss-nested cssnano/cssnano
csstree/csstree sass/dart-sass sass/embedded-host-node Sass-Embedded/Ruby
rollup/rollup rollup/plugins unjs/unbuild unjs/nitro unjs/nuxt
vitest-dev/vitest storybookjs/storybook sveltejs/kit withastro/astro
vuejs/core vuejs/language-tools vueuse/vueuse vercel/swr TanStack/query
biomejs/biome oxc-project/oxc swc-project/swc webpack/webpack webpack/webpack-cli
""".split()
aliases={"autoprefixer/autoprefixer":"postcss/autoprefixer","unjs/nitro":"nitrojs/nitro","unjs/nuxt":"nuxt/nuxt","Sass-Embedded/Ruby":"sass-contrib/sass-embedded-host-ruby"}
if __name__=="__main__":
    run_cohort([aliases.get(repo,repo) for repo in repositories],"web-build-tooling")
