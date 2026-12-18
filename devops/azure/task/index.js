// Tarefa de Azure Pipelines do Nagare Kanban (NGK-141, F1b DevOps). Invólucro fino da
// CLI devops/nagare.py, sem dependências do npm: lê as entradas que o agente põe em
// INPUT_<NOME>, passa para NAGARE_* e roda devops/nagare_ci.py com o Python do agente.
// A CLI vem desta pasta (se copiada antes do upload) ou é baixada da tag (cliRef).
'use strict';

const fs = require('fs');
const https = require('https');
const os = require('os');
const path = require('path');
const { spawnSync } = require('child_process');

const CLI_BASE = 'https://raw.githubusercontent.com/phkolbe/nagare-kanban';
const FILES = ['nagare.py', 'nagare_ci.py'];

// Entrada da tarefa → variável que o nagare_ci.py lê.
const INPUTS = {
  command: 'NAGARE_COMMAND',
  apiUrl: 'NAGARE_URL',
  token: 'NAGARE_TOKEN',
  env: 'NAGARE_ENV',
  version: 'NAGARE_VERSION',
  service: 'NAGARE_SERVICE',
  result: 'NAGARE_RESULT',
  cards: 'NAGARE_CARDS',
  since: 'NAGARE_SINCE',
  pipeline: 'NAGARE_PIPELINE',
  status: 'NAGARE_STATUS',
  outcome: 'NAGARE_OUTCOME',
  runId: 'NAGARE_RUN_ID',
  branch: 'NAGARE_BRANCH',
  link: 'NAGARE_LINK',
  file: 'NAGARE_FILE',
  deployment: 'NAGARE_DEPLOYMENT',
  repo: 'NAGARE_REPO',
  actorKind: 'NAGARE_ACTOR_KIND',
  insecure: 'NAGARE_INSECURE',
  dryRun: 'NAGARE_DRY_RUN',
  json: 'NAGARE_JSON',
  failOnError: 'NAGARE_FAIL_ON_ERROR',
  failOnNotReady: 'NAGARE_FAIL_ON_NOT_READY',
  args: 'NAGARE_ARGS',
  state: 'NAGARE_STATE',
  flag: 'NAGARE_FLAG',
  percentage: 'NAGARE_PERCENTAGE',
  audience: 'NAGARE_AUDIENCE',
  provider: 'NAGARE_PROVIDER',
  id: 'NAGARE_ID',
  title: 'NAGARE_TITLE',
  description: 'NAGARE_DESCRIPTION',
  severity: 'NAGARE_SEVERITY',
  package: 'NAGARE_PACKAGE',
  packageVersion: 'NAGARE_PACKAGE_VERSION',
  fixedVersion: 'NAGARE_FIXED_VERSION',
  rule: 'NAGARE_RULE',
  scanner: 'NAGARE_SCANNER',
  repoName: 'NAGARE_REPO_NAME',
  tool: 'NAGARE_TOOL',
  header: 'NAGARE_HEADER',
  prMode: 'NAGARE_PR_MODE',
  prProvider: 'NAGARE_PR_PROVIDER',
  prNumber: 'NAGARE_PR_NUMBER',
  prTitle: 'NAGARE_PR_TITLE',
  prSha: 'NAGARE_PR_SHA',
  format: 'NAGARE_FORMAT',
  out: 'NAGARE_OUT',
};

// Só valem para o comando que as mostra (o agente manda o padrão das escondidas também).
const ONLY_FOR = {
  result: 'deploy',
  status: 'pipeline',
  outcome: 'pipeline',
};

function input(name) {
  const value = process.env['INPUT_' + name.replace(/ /g, '_').toUpperCase()];
  return value === undefined ? '' : value.trim();
}

function fail(message) {
  console.log('##vso[task.logissue type=error]' + message);
  console.log('##vso[task.complete result=Failed;]' + message);
  process.exitCode = 2;
}

function download(url, target, redirects) {
  return new Promise((resolve, reject) => {
    https
      .get(url, (response) => {
        const status = response.statusCode || 0;
        if (status >= 300 && status < 400 && response.headers.location && redirects < 5) {
          response.resume();
          resolve(download(new URL(response.headers.location, url).toString(), target, redirects + 1));
          return;
        }
        if (status !== 200) {
          response.resume();
          reject(new Error('HTTP ' + status + ' em ' + url));
          return;
        }
        const part = target + '.part';
        const out = fs.createWriteStream(part);
        response.pipe(out);
        out.on('finish', () => out.close(() => {
          fs.renameSync(part, target);
          resolve(target);
        }));
        out.on('error', reject);
      })
      .on('error', reject);
  });
}

async function cliFolder() {
  if (FILES.every((name) => fs.existsSync(path.join(__dirname, name)))) {
    return __dirname;
  }
  const ref = input('cliRef') || 'devops-v0.2.0';
  const base = (input('cliUrl') || CLI_BASE + '/' + ref + '/devops').replace(/\/+$/, '');
  const temp = process.env.AGENT_TEMPDIRECTORY || os.tmpdir();
  const folder = path.join(temp, 'nagare-cli-' + ref.replace(/[^\w.-]/g, '_'));
  fs.mkdirSync(folder, { recursive: true });
  for (const name of FILES) {
    const target = path.join(folder, name);
    if (!fs.existsSync(target)) {
      await download(base + '/' + name, target, 0);
    }
  }
  return folder;
}

function python() {
  const chosen = input('python');
  const candidates = chosen ? [chosen] : process.platform === 'win32' ? ['python', 'py', 'python3'] : ['python3', 'python'];
  for (const exe of candidates) {
    const probe = spawnSync(exe, ['--version'], { stdio: 'ignore' });
    if (!probe.error && probe.status === 0) {
      return exe;
    }
  }
  return null;
}

async function main() {
  const command = input('command');
  const env = Object.assign({}, process.env);
  for (const [name, variable] of Object.entries(INPUTS)) {
    if (ONLY_FOR[name] && ONLY_FOR[name] !== command) {
      continue;
    }
    const value = input(name);
    if (value !== '') {
      env[variable] = value;
    }
  }
  const exe = python();
  if (!exe) {
    fail('não achei o Python (3.10 ou mais novo) no agente; informe a entrada python');
    return;
  }
  let folder;
  try {
    folder = await cliFolder();
  } catch (error) {
    fail('não consegui baixar a CLI do Nagare: ' + error.message);
    return;
  }
  const done = spawnSync(exe, [path.join(folder, 'nagare_ci.py')], { stdio: 'inherit', env });
  if (done.error) {
    fail('não consegui rodar o Python: ' + done.error.message);
    return;
  }
  const code = done.status === null ? 2 : done.status;
  if (code !== 0) {
    console.log('##vso[task.complete result=Failed;]nagare saiu com ' + code);
    process.exitCode = code;
  }
}

main().catch((error) => fail(String(error && error.message ? error.message : error)));
