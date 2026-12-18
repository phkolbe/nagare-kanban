// Passo de Jenkins do Nagare Kanban (NGK-141, F1b DevOps): shared library com a pasta
// devops/jenkins como "Library Path". Invólucro fino da CLI devops/nagare.py: baixa a CLI
// e o devops/nagare_ci.py da tag, põe as entradas em NAGARE_* e roda com o Python do
// agente (3.10 ou mais novo). Uso no README.md desta pasta.
//
//   nagare command: 'deploy', env: 'hml', version: env.TAG_NAME, cards: 'auto'
//   nagare command: 'pipeline', pipeline: 'ci', status: 'finished', outcome: 'success'
//   def r = nagare(command: 'readiness', cards: 'NGK-1,NGK-2', failOnNotReady: false)
//   if (r.ready) { ... }

import groovy.transform.Field

@Field static final String CLI_REF = 'devops-v0.2.0'
@Field static final String CLI_BASE = 'https://raw.githubusercontent.com/phkolbe/nagare-kanban'

// Parâmetro do passo → variável que o nagare_ci.py lê.
@Field static final Map<String, String> INPUTS = [
    command        : 'NAGARE_COMMAND',
    env            : 'NAGARE_ENV',
    version        : 'NAGARE_VERSION',
    service        : 'NAGARE_SERVICE',
    result         : 'NAGARE_RESULT',
    cards          : 'NAGARE_CARDS',
    since          : 'NAGARE_SINCE',
    pipeline       : 'NAGARE_PIPELINE',
    status         : 'NAGARE_STATUS',
    outcome        : 'NAGARE_OUTCOME',
    runId          : 'NAGARE_RUN_ID',
    branch         : 'NAGARE_BRANCH',
    link           : 'NAGARE_LINK',
    file           : 'NAGARE_FILE',
    deployment     : 'NAGARE_DEPLOYMENT',
    repo           : 'NAGARE_REPO',
    actorKind      : 'NAGARE_ACTOR_KIND',
    insecure       : 'NAGARE_INSECURE',
    dryRun         : 'NAGARE_DRY_RUN',
    json           : 'NAGARE_JSON',
    failOnError    : 'NAGARE_FAIL_ON_ERROR',
    failOnNotReady : 'NAGARE_FAIL_ON_NOT_READY',
    args           : 'NAGARE_ARGS',
    state          : 'NAGARE_STATE',
    flag           : 'NAGARE_FLAG',
    percentage     : 'NAGARE_PERCENTAGE',
    audience       : 'NAGARE_AUDIENCE',
    provider       : 'NAGARE_PROVIDER',
    id             : 'NAGARE_ID',
    title          : 'NAGARE_TITLE',
    description    : 'NAGARE_DESCRIPTION',
    severity       : 'NAGARE_SEVERITY',
    package        : 'NAGARE_PACKAGE',
    packageVersion : 'NAGARE_PACKAGE_VERSION',
    fixedVersion   : 'NAGARE_FIXED_VERSION',
    rule           : 'NAGARE_RULE',
    scanner        : 'NAGARE_SCANNER',
    repoName       : 'NAGARE_REPO_NAME',
    tool           : 'NAGARE_TOOL',
    header         : 'NAGARE_HEADER',
    prMode         : 'NAGARE_PR_MODE',
    prProvider     : 'NAGARE_PR_PROVIDER',
    prNumber       : 'NAGARE_PR_NUMBER',
    prTitle        : 'NAGARE_PR_TITLE',
    prSha          : 'NAGARE_PR_SHA',
    format         : 'NAGARE_FORMAT',
    out            : 'NAGARE_OUT',
    url            : 'NAGARE_URL',
]

@Field static final List<String> OPTIONS = ['credentialsId', 'ref', 'cliUrl', 'python']

// Baixa a CLI uma vez por tag (fica na pasta temporária do workspace).
@Field static final String FETCH = '''\
import os, sys, urllib.request
base, folder = sys.argv[1].rstrip("/"), sys.argv[2]
os.makedirs(folder, exist_ok=True)
for name in ("nagare.py", "nagare_ci.py"):
    path = os.path.join(folder, name)
    if not os.path.isfile(path):
        urllib.request.urlretrieve(base + "/" + name, path + ".part")
        os.replace(path + ".part", path)
'''

/**
 * Roda a CLI do Nagare e devolve [exitCode: 0|1|2, ready: true|false|null].
 *
 * Além das entradas acima: credentialsId (credencial "Secret text" com o token, padrão
 * 'nagare-token'), ref (a tag da CLI, padrão CLI_REF), cliUrl (outra base para baixar a
 * CLI, como um espelho interno) e python (o executável, padrão python3 ou python).
 */
def call(Map params = [:]) {
    def unknown = params.keySet().findAll { !(it in INPUTS.keySet()) && !(it in OPTIONS) }
    if (unknown) {
        error "nagare: parâmetro desconhecido: ${unknown.join(', ')}"
    }
    if (!params.command) {
        error 'nagare: informe command (git, deploy, pipeline, send, readiness, pr-status, notes, feature, incident, vulnerability ou native)'
    }

    def unix = isUnix()
    def ref = params.ref ?: CLI_REF
    def base = params.cliUrl ?: "${CLI_BASE}/${ref}/devops"
    def dir = "${env.WORKSPACE_TMP ?: pwd(tmp: true)}/nagare-cli-${ref}"
    def output = "${dir}/saida-${env.BUILD_NUMBER ?: '0'}-${System.nanoTime()}.txt"
    def python = params.python ?: (unix ? 'python3' : 'python')
    writeFile file: "${dir}/fetch.py", text: FETCH

    def vars = ["NAGARE_DIR=${dir}", "NAGARE_CLI_BASE=${base}", "NAGARE_PYTHON=${python}",
                "NAGARE_OUTPUT=${output}"]
    INPUTS.each { name, variable ->
        def value = params[name]
        if (value != null && "${value}" != '') {
            vars << "${variable}=${value}"
        }
    }

    def code = 0
    withEnv(vars) {
        withCredentials([string(credentialsId: params.credentialsId ?: 'nagare-token',
                                variable: 'NAGARE_TOKEN')]) {
            if (unix) {
                sh(label: 'nagare: CLI',
                   script: '"$NAGARE_PYTHON" "$NAGARE_DIR/fetch.py" "$NAGARE_CLI_BASE" "$NAGARE_DIR"')
                code = sh(label: 'nagare', returnStatus: true,
                          script: '"$NAGARE_PYTHON" "$NAGARE_DIR/nagare_ci.py"')
            } else {
                bat(label: 'nagare: CLI',
                    script: '@"%NAGARE_PYTHON%" "%NAGARE_DIR%\\fetch.py" "%NAGARE_CLI_BASE%" "%NAGARE_DIR%"')
                code = bat(label: 'nagare', returnStatus: true,
                           script: '@"%NAGARE_PYTHON%" "%NAGARE_DIR%\\nagare_ci.py"')
            }
        }
    }

    def result = [exitCode: code, ready: null]
    if (fileExists(output)) {
        readFile(output).readLines().each { line ->
            def parts = line.split('=', 2)
            if (parts.length == 2 && parts[0] == 'ready') {
                result.ready = parts[1] == 'true'
            }
            if (parts.length == 2 && parts[0] == 'exit-code') {
                result.exitCode = parts[1] as Integer
            }
        }
    }
    if (code != 0) {
        error "nagare: a CLI saiu com ${code}"
    }
    return result
}
