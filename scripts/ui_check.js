// Valida a UI inteira em Chromium headless: DOM de cada vista, erros de console, M5 com balanço de massa ligado por padrão.
const { chromium } = require('playwright');
const fs = require('fs');
const URL = process.env.URL || 'http://127.0.0.1:8765/';
const rows = []; const rec = (name, ok, detail = '') => { rows.push({ name, ok: !!ok, detail }); console.log((ok ? 'PASS ' : 'FAIL ') + name + (detail ? ' — ' + detail : '')); };
(async () => {
  const b = await chromium.launch(); const ctx = await b.newContext({ viewport: { width: 1480, height: 1200 } });
  const pg = await ctx.newPage(); const errs = [];
  pg.on('console', m => { if (m.type() === 'error') errs.push(m.text()); }); pg.on('pageerror', e => errs.push('PAGEERR ' + e.message));
  const open = async (params) => { await pg.goto(URL); await pg.evaluate(p => localStorage.setItem('bhip.params', JSON.stringify(p)), params || {}); await pg.reload(); await pg.waitForSelector('#rail a'); await pg.waitForTimeout(500); };
  const go = async v => { await pg.click(`a[data-view=${v}]`); await pg.waitForTimeout(900); };
  const has = async (sel, label) => rec('DOM ' + label, (await pg.locator(sel).count()) > 0, sel);

  // ---- modo batch (valores padrão)
  await open({});
  rec('rail com 8 vistas', (await pg.locator('#rail a[data-view]').count()) === 8, String(await pg.locator('#rail a[data-view]').count()));
  await go('equipment'); await has('#elev svg', 'equipamento: elevação SVG'); await has('#plan svg', 'equipamento: planta SVG'); await has('#vols table', 'equipamento: tabela de volumes');
  await go('medium'); await has('[data-k=rheology]', 'meio: reologia'); await has('[data-k=coalescence]', 'meio: coalescência');
  await go('analytic'); await pg.waitForTimeout(600); rec('analítica: tabela com itens', (await pg.locator('#main table tbody tr').count()) > 5);
  await go('cfd'); await has('#main .panel', 'CFD: painéis');
  await go('predict'); await pg.click('#prun'); await pg.waitForTimeout(1200); rec('predição: gráficos de sensibilidade', (await pg.locator('#sens svg').count()) >= 4);
  await pg.click('#orun'); await pg.waitForTimeout(1500); rec('predição: resultado da otimização', (await pg.locator('#opt .alert').count()) > 0 && (await pg.locator('#och svg').count()) > 0);
  await go('experimental'); await has('#xcsv', 'experimental: CSV');
  await go('trace'); await has('#main .panel', 'rastreabilidade: painel');
  await go('twin'); const usef0 = await pg.isChecked('#usef'); rec('M5 batch: balanço de massa desligado por padrão', usef0 === false);

  // ---- fed-batch: balanço ligado por padrão
  await open({ operation_mode: 'fed_batch', n_impellers: 1, V0_L: 1.2, Vf_L: 1.9 });
  await go('twin'); rec('M5 fed_batch: balanço de massa (feeding.py) ATIVO por padrão', await pg.isChecked('#usef'));
  await pg.selectOption('#fstr', 'exp'); await pg.waitForTimeout(500);
  rec('M5: trocar estratégia mantém balanço ativo', await pg.isChecked('#usef'), 'estratégia = exp');
  await pg.uncheck('#usef'); await pg.selectOption('#fstr', 'pulses'); await pg.waitForTimeout(500);
  rec('M5: escolher estratégia religa o balanço mesmo se estava desligado', await pg.isChecked('#usef'), 'estratégia = pulsos');
  await pg.click('#trun'); await pg.waitForTimeout(2500);
  rec('M5: resultado com perfil de alimentação (balanço)', (await pg.locator('#f1 svg').count()) > 0 && (await pg.locator('#f2 svg').count()) > 0);
  rec('M5: faixa de validade por instante', (await pg.locator('#tres [aria-label="validade por instante"] i').count()) >= 10);
  const kp = await pg.locator('#tres .note').first().innerText(); rec('M5: contagem de status exibida', /calculados/.test(kp), kp);

  // ---- geometria inválida: pontos mostrados, não descartados, e alerta bloqueante em M0
  await open({ operation_mode: 'fed_batch', n_impellers: 2, V0_L: 1.0, Vf_L: 1.9 });
  await go('equipment'); await pg.waitForTimeout(800); rec('M0: alerta bloqueante para geometria inválida (t0)', (await pg.locator('#geomerr .alert.fail').count()) > 0);
  await go('twin'); await pg.click('#trun'); await pg.waitForTimeout(2000);
  const t = await pg.locator('#tres').innerText(); rec('M5: pontos geometricamente inválidos sinalizados (não descartados)', /geometricamente inválidos/.test(t) && /geometria inválida/.test(t));
  await pg.screenshot({ path: 'ui_m5_invalid.png', fullPage: false });

  // ---- entrada inválida rejeitada pela API e exibida
  await open({ Dt: 0 }); await go('equipment'); await pg.waitForTimeout(800);
  rec('M0: entrada inválida (Dt = 0) exibida como rejeitada pela API', /rejeitada/.test(await pg.locator('#geomerr').innerText()));

  const unexpected = errs.filter(e => !/422/.test(e));
  rec('sem erros de console/JS (exceto 422 esperados de entradas inválidas)', unexpected.length === 0, unexpected.join(' | ').slice(0, 300));
  const f = rows.filter(r => !r.ok).length;
  const md = ['# Validação da UI (Chromium headless)', '', `**${rows.length - f}/${rows.length} aprovados**`, '', '| Verificação | Resultado | Detalhe |', '|---|---|---|', ...rows.map(r => `| ${r.name} | ${r.ok ? '✅' : '❌'} | ${r.detail.replace(/\|/g, '/')} |`)].join('\n');
  fs.writeFileSync('ui_report.md', md + '\n'); if (process.env.GITHUB_STEP_SUMMARY) fs.appendFileSync(process.env.GITHUB_STEP_SUMMARY, md + '\n');
  await b.close(); process.exit(f ? 1 : 0);
})();
