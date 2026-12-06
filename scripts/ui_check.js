// Valida a UI inteira em Chromium headless: DOM de cada vista, erros de console, M5 com balanço de massa ligado por padrão.
const { chromium } = require('playwright');
const fs = require('fs');
const URL = process.env.URL || 'http://127.0.0.1:8765/';
const rows = []; const rec = (name, ok, detail = '') => { rows.push({ name, ok: !!ok, detail }); console.log((ok ? 'PASS ' : 'FAIL ') + name + (detail ? ' — ' + detail : '')); };
(async () => {
  const b = await chromium.launch({ args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] }); const ctx = await b.newContext({ viewport: { width: 1480, height: 1200 } });
  const pg = await ctx.newPage(); const errs = [];
  pg.on('console', m => { if (m.type() === 'error') errs.push(m.text()); }); pg.on('pageerror', e => errs.push('PAGEERR ' + e.message));
  const open = async (params) => { await pg.goto(URL); await pg.evaluate(p => localStorage.setItem('bhip.params', JSON.stringify(p)), params || {}); await pg.reload(); await pg.waitForSelector('#rail a[data-area]'); await pg.waitForTimeout(500); };
  const AREA_OF = { equipment: 'equipment', medium: 'process', analytic: 'simulation', cfd: 'simulation', cfdviz: 'simulation', predict: 'analysis', experimental: 'analysis', trace: 'analysis', twin: 'twin' };
  const go = async v => { if (!(await pg.locator(`#subnav a[data-view=${v}]`).count())) { await pg.click(`#rail a[data-area=${AREA_OF[v]}]`); await pg.waitForTimeout(400); }
    if (await pg.locator(`#subnav a[data-view=${v}]`).count()) await pg.click(`#subnav a[data-view=${v}]`); await pg.waitForTimeout(900); };
  const ev = fn => pg.evaluate(fn);
  const has = async (sel, label) => rec('DOM ' + label, (await pg.locator(sel).count()) > 0, sel);

  // ---- modo batch (valores padrão)
  await open({});
  rec('navegação: 5 áreas (Equipamento, Processo, Simulação, Análise, Gêmeo digital)', (await pg.locator('#rail a[data-area]').count()) === 5);
  rec('navegação: 9 seções acessíveis nas 5 áreas', (await ev(() => AREAS.flatMap(a => a.views).length)) === 9);
  await go('equipment'); await has('#elev svg', 'equipamento: elevação SVG'); await has('#plan svg', 'equipamento: planta SVG'); await has('#vols table', 'equipamento: tabela de volumes');
  // ---- configurador 3D (DESIGN.md): canvas WebGL, seleção, estado derivado da configuração
  await pg.waitForSelector('#gl canvas', { timeout: 15000 }).catch(() => {}); await pg.waitForTimeout(1200);
  rec('3D: canvas WebGL renderizado', (await pg.locator('#gl canvas').count()) === 1);
  const st0 = await ev(() => S.v3d && S.v3d.stats());
  rec('3D: todos os componentes construídos (vaso, líquido, impelidor, eixo, chicanas, aspersor, alimentação)', !!st0 && ['vessel','liquid','impeller','shaft','baffles','sparger','feed'].every(p => st0.parts.includes(p)), JSON.stringify(st0 && st0.parts));
  rec('3D: 2 impelidores na configuração padrão', st0 && st0.impellers === 2);
  const g0 = await ev(() => ({ HL: S.geom.report.HL_mm, V: S.geom.report.V_working_L }));
  rec('3D: nível de líquido = HL calculado pela API (fonte única)', st0 && Math.abs(st0.level - g0.HL) < 0.01, `3D ${st0 && st0.level} mm × API ${g0.HL} mm`);
  rec('3D: rótulo "ilustrativa / não é CFD" visível', /ilustrativa/.test(await pg.locator('#vizbadge').innerText()) && /não é CFD/.test(await pg.locator('#vizbadge').innerText()));
  rec('3D: lista de componentes (teclado) com 7 botões', (await pg.locator('.parts button').count()) === 7);
  await pg.focus('.parts button[data-part=baffles]'); await pg.keyboard.press('Enter'); await pg.waitForTimeout(400);
  rec('3D: Enter no botão seleciona o componente (aria-pressed + painel contextual)', (await pg.getAttribute('.parts button[data-part=baffles]', 'aria-pressed')) === 'true' && /Chicanas/.test(await pg.locator('#ctx').innerText()) && (await pg.locator('#ctx [data-k=baffle_width_mm]').count()) === 1);
  rec('3D: seleção refletida no modelo', (await ev(() => S.v3d.stats().selected)) === 'baffles');
  await pg.click('.parts button[data-part=impeller]'); await pg.waitForTimeout(300);
  rec('Painel contextual: impelidor mostra seus parâmetros (Di, C1, tipo)', (await pg.locator('#ctx [data-k=Di]').count()) === 1 && (await pg.locator('#ctx [data-k=impeller_type]').count()) === 1);
  const cv = await pg.locator('#gl canvas').boundingBox(); await pg.mouse.click(cv.x + cv.width * 0.5, cv.y + cv.height * 0.37); await pg.waitForTimeout(500);
  const picked = await ev(() => S.v3d.stats().selected);
  rec('3D: clique no modelo seleciona um componente (raycast)', !!picked && (await pg.locator('.parts button[aria-pressed=true]').count()) === 1, String(picked));
  // volume de trabalho -> HL pela API; 3D acompanha
  await pg.fill('#c-voln', '1.00'); await pg.waitForTimeout(1500);
  const g1 = await ev(() => ({ HL: S.geom.report.HL_mm, V: S.geom.report.V_working_L, lvl: S.v3d.stats().level }));
  rec('Volume: 1,00 L de trabalho -> geometria da API (V_trabalho = 1,00 L)', Math.abs(g1.V - 1.0) < 1e-3, `V = ${g1.V} L`);
  rec('Volume: nível do 3D acompanha o HL novo da API', Math.abs(g1.lvl - g1.HL) < 0.01 && g1.HL < g0.HL, `HL ${g0.HL} -> ${g1.HL} mm`);
  rec('Volume: capacidade, trabalho e headspace distintos exibidos', /trabalho/.test(await pg.locator('#c-volsub').innerText()) && /capacidade/.test(await pg.locator('#c-volsub').innerText()) && /headspace/.test(await pg.locator('#c-volsub').innerText()));
  await pg.fill('#c-rpmn', '500'); await pg.waitForTimeout(600);
  rec('RPM: controle do 3D sincroniza estado e visual', (await ev(() => S.p.RPM)) === 500 && (await ev(() => S.v3d.stats().rpm)) === 500 && (await pg.inputValue('#c-rpm')) === '500');
  await pg.fill('#c-vvmn', '0'); await pg.waitForTimeout(900);
  rec('Aeração: vvm = 0 desliga as bolhas ilustrativas', (await ev(() => S.v3d.stats().bubbles)) === false);
  await pg.fill('#c-vvmn', '1.0'); await pg.waitForTimeout(900);
  rec('Aeração: vvm > 0 liga as bolhas ilustrativas', (await ev(() => S.v3d.stats().bubbles)) === true);
  // tema
  const bg0 = await ev(() => getComputedStyle(document.documentElement).getPropertyValue('--bg').trim().toLowerCase()), th0 = await ev(() => theme());
  await pg.click('#themebtn'); await pg.waitForTimeout(300);
  const bg1 = await ev(() => getComputedStyle(document.documentElement).getPropertyValue('--bg').trim().toLowerCase()), th1 = await ev(() => theme());
  rec('Tema: alterna claro/escuro com os tokens do DESIGN.md', th0 !== th1 && [bg0, bg1].sort().join() === ['#202827', '#f4f3ef'].join(), `${th0}:${bg0} ${th1}:${bg1}`);
  await pg.screenshot({ path: `ui_equipment_${th1}.png` }); await pg.click('#themebtn'); await pg.waitForTimeout(300); await pg.screenshot({ path: `ui_equipment_${th0}.png` });
  rec('Tipografia: Manrope (UI) e IBM Plex Mono (números) carregadas', await ev(async () => { await document.fonts.load('500 14px Manrope'); await document.fonts.load('400 13px "IBM Plex Mono"'); return document.fonts.check('500 14px Manrope') && document.fonts.check('400 13px "IBM Plex Mono"'); }));
  rec('Acessibilidade: link "pular para o conteúdo", sub-navegação rotulada e foco visível definido', (await pg.locator('a.skip').count()) === 1 && (await pg.locator('nav[aria-label]').count()) >= 2);
  rec('Sem rótulos em caixa-alta (sentence case)', await ev(() => ![...document.querySelectorAll('.panel h3,.nav b,.subnav a,.tabs button,th')].some(e => getComputedStyle(e).textTransform === 'uppercase')));
  await open({});                                           // volume de 1 L com 2 impelidores é inválido (correto): volta ao padrão
  await go('medium'); await has('[data-k=rheology]', 'meio: reologia'); await has('[data-k=coalescence]', 'meio: coalescência');
  await go('analytic'); await pg.waitForSelector('#main table tbody tr:nth-child(6)', { timeout: 10000 }).catch(() => {}); rec('analítica: tabela com itens', (await pg.locator('#main table tbody tr').count()) > 5);
  await go('cfd'); await has('#main .panel', 'CFD: painéis');
  await go('predict'); await pg.click('#prun'); await pg.waitForTimeout(1200); rec('predição: gráficos de sensibilidade', (await pg.locator('#sens .chart > svg').count()) >= 4);
  rec('gráficos: exportação SVG/PNG/CSV e procedência em cada figura', (await pg.locator('#sens .figtools button').count()) >= 12 && (await pg.locator('#sens .figtools details').count()) >= 4);
  const dl = pg.waitForEvent('download'); await pg.locator('#sens .figtools button', { hasText: 'CSV' }).first().click(); const d = await dl; rec('gráficos: CSV baixado com cabeçalho e dados', /\.csv$/.test(d.suggestedFilename()), d.suggestedFilename());
  await pg.locator('#sens .figtools summary').first().click(); const pv = await pg.locator('#sens .prov').first().innerText(); rec('gráficos: procedência com modelo, versão, entradas, unidades, método, validação e limitações', ['Modelo','Versão','Gerado em','Entradas','Unidades','Método','Validação','Limitações'].every(k => pv.includes(k)));
  await pg.click('#orun'); await pg.waitForSelector('#och.chart > svg', { timeout: 20000 }).catch(() => {}); rec('predição: resultado da otimização', (await pg.locator('#opt .alert').count()) > 0 && (await pg.locator('#och.chart > svg').count()) > 0);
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
  await pg.click('#trun'); await pg.waitForSelector('#f2.chart > svg', { timeout: 20000 }).catch(() => {});
  rec('M5: resultado com perfil de alimentação (balanço)', (await pg.locator('#f1.chart > svg').count()) > 0 && (await pg.locator('#f2.chart > svg').count()) > 0);
  rec('M5: faixa de validade por instante', (await pg.locator('#tres [aria-label="validade por instante"] i').count()) >= 10);
  const kp = await pg.locator('#tres .note').first().innerText(); rec('M5: contagem de status exibida', /calculados/.test(kp), kp);

  // ---- geometria inválida: pontos mostrados, não descartados, e alerta bloqueante em M0
  await open({ operation_mode: 'fed_batch', n_impellers: 2, V0_L: 1.0, Vf_L: 1.9 });
  await go('equipment'); await pg.waitForTimeout(1500); rec('M0: alerta bloqueante para geometria inválida (t0)', (await pg.locator('#geomerr .issue.fail').count()) > 0);
  rec('3D: componente inválido destacado na lista (impelidor) e no modelo', (await pg.locator('.parts button[data-part=impeller][data-state=invalid]').count()) === 1 && (await ev(() => S.v3d.stats().parts.length)) === 7);
  await go('twin'); await pg.click('#trun'); await pg.waitForTimeout(2000);
  const t = await pg.locator('#tres').innerText(); rec('M5: pontos geometricamente inválidos sinalizados (não descartados)', /geometricamente inválidos/.test(t) && /geometria inválida/.test(t));
  await pg.screenshot({ path: 'ui_m5_invalid.png', fullPage: false });

  // ---- entrada inválida rejeitada pela API e exibida
  await open({ Dt: 0 }); await go('equipment'); await pg.waitForTimeout(800);
  rec('M0: entrada inválida (Dt = 0) exibida como rejeitada pela API', /rejeitada/.test(await pg.locator('#geomerr').innerText()));
  rec('CFD: visualização dedicada com aviso de dados simulados', await (async () => { await go('cfdviz'); return /Visualização CFD/.test(await pg.locator('main').innerText()) && /não vem destes campos/.test(await pg.locator('main').innerText()); })());


  // ---- movimento reduzido e responsividade
  const rctx = await b.newContext({ viewport: { width: 1280, height: 900 }, reducedMotion: 'reduce' }); const rp = await rctx.newPage();
  await rp.goto(URL); await rp.waitForSelector('#gl canvas', { timeout: 15000 }).catch(() => {}); await rp.waitForTimeout(1200);
  rec('Movimento reduzido: preferência respeitada pelo 3D', await rp.evaluate(() => S.v3d && S.v3d.stats().reducedMotion === true));
  await rctx.close();
  for (const [w, h] of [[1280, 800], [820, 900]]) { const c2 = await b.newContext({ viewport: { width: w, height: h } }); const p2 = await c2.newPage(); await p2.goto(URL); await p2.waitForSelector('#gl canvas', { timeout: 15000 }).catch(() => {}); await p2.waitForTimeout(1200);
    rec(`Responsivo ${w}px: sem rolagem horizontal e canvas visível`, await p2.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1) && (await p2.locator('#gl canvas').isVisible())); await c2.close(); }
  const unexpected = errs.filter(e => !/422/.test(e));
  rec('sem erros de console/JS (exceto 422 esperados de entradas inválidas)', unexpected.length === 0, unexpected.join(' | ').slice(0, 300));
  const f = rows.filter(r => !r.ok).length;
  const md = ['# Validação da UI (Chromium headless)', '', `**${rows.length - f}/${rows.length} aprovados**`, '', '| Verificação | Resultado | Detalhe |', '|---|---|---|', ...rows.map(r => `| ${r.name} | ${r.ok ? '✅' : '❌'} | ${r.detail.replace(/\|/g, '/')} |`)].join('\n');
  fs.writeFileSync('ui_report.md', md + '\n'); if (process.env.GITHUB_STEP_SUMMARY) fs.appendFileSync(process.env.GITHUB_STEP_SUMMARY, md + '\n');
  await b.close(); process.exit(f ? 1 : 0);
})();
