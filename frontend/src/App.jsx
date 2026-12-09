import { useCallback, useEffect, useMemo, useState } from 'react'

const tabs = ['队册廊', '水位牌', '入队席', '出队席', '波迹屏', '综合哨', '演阵表', '机况条']

async function api(path, opts) {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...opts,
  })
  if (!res.ok) {
    const t = await res.text()
    throw new Error(t || res.statusText)
  }
  return res.json()
}

function Badge({ ok, text }) {
  return <span className={`badge ${ok ? 'ok' : 'bad'}`}>{text}</span>
}

function LevelGauge({ level, depth = 32 }) {
  const pct = Math.max(0, Math.min(100, ((Number(level) || 0) / depth) * 100))
  return (
    <div className="gauge-wrap">
      <div className="label">水位柱</div>
      <div className="gauge" aria-hidden="true">
        <div className="gauge-fill" style={{ height: `${pct}%` }} />
      </div>
      <div className="gauge-meta">{level ?? '-'} / {depth}</div>
    </div>
  )
}

function LineEditor({ inst, busy, onSubmit }) {
  const [af, setAf] = useState(inst.已生效几乎满线)
  const [ae, setAe] = useState(inst.已生效几乎空线)
  const [err, setErr] = useState('')
  useEffect(() => {
    setAf(inst.待生效?.几乎满线 ?? inst.已生效几乎满线)
    setAe(inst.待生效?.几乎空线 ?? inst.已生效几乎空线)
  }, [inst.编号, inst.待生效, inst.已生效几乎满线, inst.已生效几乎空线])
  return (
    <div className="line-editor">
      <label>几乎满线
        <input type="number" min="0" max={inst.深度} value={af}
          onChange={(e) => setAf(Number(e.target.value))} />
      </label>
      <label>几乎空线
        <input type="number" min="0" max={inst.深度} value={ae}
          onChange={(e) => setAe(Number(e.target.value))} />
      </label>
      <button className="btn ghost" disabled={busy}
        onClick={() => onSubmit(inst.编号, af, ae, setErr)}>记红单</button>
      {err && <span className="note bad-text">{err}</span>}
    </div>
  )
}

export default function App() {
  const [tab, setTab] = useState('队册廊')
  const [busy, setBusy] = useState(false)
  const [flash, setFlash] = useState('')
  const [status, setStatus] = useState(null)
  const [catalog, setCatalog] = useState(null)
  const [config, setConfig] = useState(null)
  const [level, setLevel] = useState(null)
  const [wave, setWave] = useState(null)
  const [limits, setLimits] = useState(null)
  const [synth, setSynth] = useState(null)
  const [drills, setDrills] = useState([])
  const [drillRows, setDrillRows] = useState([])
  const [exportText, setExportText] = useState('')

  const depthHint = useMemo(() => {
    const last = (wave?.节拍 || []).slice(-1)[0]
    if (!last) return 32
    if (last.深度档 === 0) return 8
    if (last.深度档 === 1) return 16
    return 32
  }, [wave])

  const refreshStatus = useCallback(async () => {
    setStatus(await api('/api/status'))
  }, [])

  const loadTab = useCallback(
    async (name) => {
      setBusy(true)
      setFlash('')
      try {
        if (name === '机况条' || name === '队册廊') await refreshStatus()
        if (name === '队册廊') {
          setCatalog(await api('/api/catalog'))
          setConfig(await api('/api/config'))
        }
        if (name === '水位牌' || name === '入队席' || name === '出队席') {
          setLevel(await api('/api/level'))
          setWave(await api('/api/wave'))
        }
        if (name === '波迹屏') setWave(await api('/api/wave'))
        if (name === '综合哨') {
          const r = await api('/api/limits')
          setLimits(r.门槛)
        }
        if (name === '演阵表') {
          const d = await api('/api/drills')
          setDrills(d.演阵 || [])
        }
      } catch (e) {
        setFlash(String(e.message || e))
      } finally {
        setBusy(false)
      }
    },
    [refreshStatus],
  )

  useEffect(() => {
    loadTab(tab)
  }, [tab, loadTab])

  useEffect(() => {
    refreshStatus().catch(() => {})
  }, [refreshStatus])

  async function requestConfig(instId, af, ae, setErr) {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/config/request', {
        method: 'POST',
        body: JSON.stringify({ 实例: instId, 几乎满线: af, 几乎空线: ae }),
      })
      setConfig(r.配置)
      setCatalog(await api('/api/catalog'))
      setFlash(`红单已登记（票${r.红单.票号}）：待下轮仿真空态装载转绿，生效前比较仍按旧线`)
      setErr('')
    } catch (e) {
      setErr(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runSim() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/sim/run', { method: 'POST' })
      setLevel({
        水位: r.仿真?.末态水位,
        满: r.仿真?.末态满,
        空: r.仿真?.末态空,
        几乎满线: r.仿真?.末态几乎满线,
        几乎空线: r.仿真?.末态几乎空线,
        票号: r.仿真?.票号,
        仿真通过: r.仿真?.通过,
        说明: r.仿真?.日志摘要,
      })
      setWave({
        节拍: r.仿真?.节拍 || [],
        置灭沿: r.仿真?.置灭沿 || [],
        装载事件: r.仿真?.装载事件 || [],
        票号: r.仿真?.票号,
        摘要: r.仿真?.日志摘要,
        通过: r.仿真?.通过,
      })
      setLimits(r.门槛)
      setConfig(r.配置)
      setCatalog(await api('/api/catalog'))
      const green = (r.仿真?.转绿清单 || []).length
      setFlash(
        r.仿真?.通过
          ? `仿真通过 · 票${r.仿真?.票号} · ${r.仿真?.耗时毫秒} ms${green ? ` · 转绿 ${green} 单` : ''}`
          : `仿真未过 · ${r.仿真?.日志摘要}`,
      )
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runSynth() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/synth/run', { method: 'POST' })
      setSynth(r.综合)
      setLimits(r.门槛)
      setFlash(r.综合?.通过 ? `综合通过 · 锁存告警 ${r.综合?.锁存告警}` : r.综合?.说明)
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runDrill(code) {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/drill/run', {
        method: 'POST',
        body: JSON.stringify({ 编号: code }),
      })
      setDrillRows((prev) => [r.结果, ...prev].slice(0, 20))
      setLimits(r.门槛)
      setFlash(`${r.结果.标题} · ${r.结果.核对通过 ? '核对通过' : '未过'} · 票${r.结果.票号}`)
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runAllDrills() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/drill/run-all', { method: 'POST' })
      setDrillRows(r.明细 || [])
      setLimits(r.门槛)
      setFlash(`整批演阵 · 未过 ${r.未过条数} · 耗时 ${r.耗时毫秒} ms`)
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function exportSummary() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/export/summary')
      setExportText(r.正文 || '')
      setFlash(r.整包通过 ? `摘要已导出 · 门闩全过 · 票${r.票号}` : '摘要已导出 · 仍有门未过')
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  const headCopy = {
    队册廊: '三套环深入册。卡片展示已生效绿线与待生效红单；改线只记红单，下轮仿真空态装载转绿。',
    水位牌: '满、空、当前水位与已生效线值。左侧水位柱按最近仿真末态抬升。',
    入队席: '写口激励看水位是否抬升；满时不得再涨。',
    出队席: '读口激励看水位是否回落；空时不得再降。',
    波迹屏: '仿真节拍时间线。线值列即接口置灭沿比较口径，与队册同轮同票。',
    综合哨: '综合锁存检查与耗时门闩。任一门红整次未完成。',
    演阵表: '内置满空与水位演阵。跑完再回综合哨核对。',
    机况条: '服务计数与工具链就绪。确认仿真器、综合器都亮。',
  }

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand-mark">
          <h1>环队</h1>
          <span>同步环形队列观测台</span>
        </div>
        <div className="live-chips">
          <span className={`chip ${status?.仿真器就绪 ? 'on' : 'off'}`}>
            仿真器 {status?.仿真器就绪 ? '就绪' : '未就绪'}
          </span>
          <span className={`chip ${status?.综合器就绪 ? 'on' : 'off'}`}>
            综合器 {status?.综合器就绪 ? '就绪' : '未就绪'}
          </span>
          <span className="chip">仿真 {status?.仿真次数 ?? 0}</span>
          <span className="chip">综合 {status?.综合次数 ?? 0}</span>
          <span className="chip ticket">票 {status?.当前票号 ?? 'T-0000'}</span>
        </div>
      </header>

      <div className="workspace">
        <nav className="rail" aria-label="观测面">
          {tabs.map((name) => (
            <button
              key={name}
              type="button"
              className={tab === name ? 'on' : ''}
              onClick={() => setTab(name)}
            >
              {name}
            </button>
          ))}
        </nav>

        <main className="stage">
          <div className="stage-head">
            <div>
              <h2>{tab}</h2>
              <p>{headCopy[tab]}</p>
            </div>
            <div className="ops">
              {(tab === '水位牌' || tab === '入队席' || tab === '出队席' || tab === '波迹屏') && (
                <button className="btn" disabled={busy} onClick={runSim}>跑仿真</button>
              )}
              {tab === '综合哨' && (
                <>
                  <button className="btn" disabled={busy} onClick={runSynth}>跑综合</button>
                  <button className="btn ghost" disabled={busy} onClick={runSim}>跑仿真</button>
                </>
              )}
              {(tab === '波迹屏' || tab === '综合哨') && (
                <button className="btn ghost" disabled={busy} onClick={exportSummary}>导出队况摘要</button>
              )}
              {tab === '演阵表' && (
                <button className="btn" disabled={busy} onClick={runAllDrills}>跑全部演阵</button>
              )}
              <button className="btn ghost" disabled={busy} onClick={() => loadTab(tab)}>刷新本面</button>
            </div>
          </div>

          {tab === '队册廊' && (
            <>
              <p className="note">当前票号：<strong>{config?.票号 ?? catalog?.票号}</strong> · 已生效线是比较、波迹、水位牌与导出的唯一口径；红单未装载前不影响任何一拍。</p>
              <div className="slot-grid">
                {(catalog?.实例 || []).map((p) => (
                  <article className={`slot ${p.线态 === '待生效' ? 'has-pending' : ''}`} key={p.编号}>
                    <span className="code">{p.编号}</span>
                    <strong>{p.队名}</strong>
                    <dl>
                      <dt>深度</dt><dd>{p.深度}</dd>
                      <dt>位宽</dt><dd>{p.位宽}</dd>
                      <dt>已生效几乎满线</dt><dd className="green-line">{p.已生效几乎满线}</dd>
                      <dt>已生效几乎空线</dt><dd className="green-line">{p.已生效几乎空线}</dd>
                    </dl>
                    {p.待生效 && (
                      <div className="pending-box">
                        <Badge ok={false} text={`红单待生效 票${p.待生效.票号}`} />
                        <div className="note">请求线 {p.待生效.几乎满线} / {p.待生效.几乎空线}</div>
                      </div>
                    )}
                    <LineEditor inst={p} busy={busy} onSubmit={requestConfig} />
                    <p className="note">{p.说明}</p>
                  </article>
                ))}
              </div>
              {config && (
                <div className="history-box">
                  <h3>线值沿革（红/绿留痕，时间戳可分）</h3>
                  <table className="plain-table">
                    <thead>
                      <tr><th>票号</th><th>实例</th><th>阶段</th><th>几乎满线</th><th>几乎空线</th><th>时间戳</th></tr>
                    </thead>
                    <tbody>
                      {config.沿革.slice().reverse().map((h, i) => (
                        <tr key={`${h.票号}-${h.实例}-${h.阶段}-${i}`}>
                          <td>{h.票号}</td><td>{h.实例}</td>
                          <td className={h.阶段.includes('红') ? 'bad-text' : 'ok-text'}>{h.阶段}</td>
                          <td>{h.几乎满线}</td><td>{h.几乎空线}</td><td>{h.时间戳}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}

          {(tab === '水位牌' || tab === '入队席' || tab === '出队席') && (
            <div className="layout-split">
              <LevelGauge level={level?.水位} depth={depthHint} />
              <div>
                <div className="meter-row">
                  <div className="meter">
                    <span className="k">水位</span>
                    <span className="v">{level?.水位 ?? '-'}</span>
                  </div>
                  <div className="meter">
                    <span className="k">{tab === '出队席' ? '空' : '满'}</span>
                    <span className="v">{tab === '出队席' ? (level?.空 ?? '-') : (level?.满 ?? '-')}</span>
                  </div>
                  <div className="meter">
                    <span className="k">几乎满线</span>
                    <span className="v green-line">{level?.几乎满线 ?? '-'}</span>
                  </div>
                  <div className="meter">
                    <span className="k">几乎空线</span>
                    <span className="v green-line">{level?.几乎空线 ?? '-'}</span>
                  </div>
                  <div className="meter">
                    <span className="k">仿真</span>
                    <span className={`v ${level?.仿真通过 ? 'ok' : 'bad'}`}>
                      {level?.仿真通过 ? '通过' : '未过/未知'}
                    </span>
                  </div>
                </div>
                <p className="note">
                  {tab === '入队席' && '对照波迹屏里写使能=是的节拍，核对水位是否按入队上升。'}
                  {tab === '出队席' && '对照波迹屏里读使能=是的节拍，核对水位是否按出队下降。'}
                  {tab === '水位牌' && (level?.说明 || '尚未跑仿真时，打开本面会自动取水位。')}
                  {level?.票号 && ` 本面票号 ${level.票号}，与波迹/队册/导出同轮同票。`}
                </p>
              </div>
            </div>
          )}

          {tab === '波迹屏' && (
            <>
              <p className="note">
                {wave?.摘要} · 票号 <strong>{wave?.票号}</strong> · 置灭沿 {wave?.置灭沿?.length ?? 0} 处 ·
                装载 {wave?.装载事件?.length ?? 0} 次
              </p>
              <div className="wave-board">
                <table>
                  <thead>
                    <tr>
                      <th>节拍</th>
                      <th>实例</th>
                      <th>写</th>
                      <th>读</th>
                      <th>满</th>
                      <th>空</th>
                      <th>几乎满</th>
                      <th>几乎空</th>
                      <th>水位</th>
                      <th>几乎满线</th>
                      <th>几乎空线</th>
                      <th>沿/事件</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(wave?.节拍 || []).slice(-60).map((r) => (
                      <tr key={`${r.节拍}-${r.深度档}`} className={r.装载事件 ? 'load-row' : ''}>
                        <td>{r.节拍}</td>
                        <td>{r.实例}</td>
                        <td>{r.写使能}</td>
                        <td>{r.读使能}</td>
                        <td>{r.满}</td>
                        <td>{r.空}</td>
                        <td className={r.几乎满 === '是' ? 'sig-on' : ''}>{r.几乎满}</td>
                        <td className={r.几乎空 === '是' ? 'sig-on' : ''}>{r.几乎空}</td>
                        <td>{r.水位}</td>
                        <td className="green-line">{r.几乎满线}</td>
                        <td className="green-line">{r.几乎空线}</td>
                        <td>
                          {(r.置灭沿 || []).map((e, i) => (
                            <span key={i} className="edge-tag">{e.信号}{e.置灭 === '置位' ? '↑' : '↓'}</span>
                          ))}
                          {r.改线请求 && <span className="req-tag">红单 {r.改线请求.实例}</span>}
                          {r.装载事件 && (
                            <span className="load-tag">
                              装载 {r.装载事件.旧几乎满线}/{r.装载事件.旧几乎空线}→
                              {r.装载事件.新几乎满线}/{r.装载事件.新几乎空线}
                            </span>
                          )}
                        </td>
                      </tr>
                    ))}
                    {!(wave?.节拍 || []).length && (
                      <tr><td colSpan={12}>尚未跑仿真，或节拍为空。</td></tr>
                    )}
                  </tbody>
                </table>
              </div>
              {exportText && <div className="export-box">{exportText}</div>}
            </>
          )}

          {tab === '综合哨' && (
            <>
              {synth && (
                <div className="meter-row">
                  <div className="meter">
                    <span className="k">锁存告警</span>
                    <span className={`v ${synth.锁存告警 ? 'bad' : 'ok'}`}>{synth.锁存告警}</span>
                  </div>
                  <div className="meter">
                    <span className="k">综合耗时</span>
                    <span className="v">{synth.耗时毫秒} ms</span>
                  </div>
                </div>
              )}
              <table className="plain-table">
                <thead>
                  <tr>
                    <th>门闩</th>
                    <th>结果</th>
                    <th>说明</th>
                  </tr>
                </thead>
                <tbody>
                  {limits &&
                    Object.entries(limits).map(([k, g]) => (
                      <tr key={k}>
                        <td>{k}</td>
                        <td><Badge ok={!!g.通过} text={g.通过 ? '通过' : '未过'} /></td>
                        <td>{g.说明}</td>
                      </tr>
                    ))}
                </tbody>
              </table>
              {exportText && <div className="export-box">{exportText}</div>}
            </>
          )}

          {tab === '演阵表' && (
            <div className="twin">
              <table className="plain-table">
                <thead>
                  <tr>
                    <th>编号</th>
                    <th>标题</th>
                    <th>期望</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {drills.map((d) => (
                    <tr key={d.编号}>
                      <td>{d.编号}</td>
                      <td>
                        <div>{d.标题}</div>
                        <div className="note">{d.说明}</div>
                      </td>
                      <td>{d.期望}</td>
                      <td>
                        <button className="btn ghost" disabled={busy} onClick={() => runDrill(d.编号)}>
                          跑演阵
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div>
                <h2 style={{ margin: '0 0 0.55rem', fontSize: '1.1rem' }}>最近结果</h2>
                {!drillRows.length && <p className="note">尚未跑演阵。</p>}
                <table className="plain-table">
                  <thead>
                    <tr>
                      <th>编号</th>
                      <th>结果</th>
                      <th>票号</th>
                      <th>说明</th>
                    </tr>
                  </thead>
                  <tbody>
                    {drillRows.map((r, i) => (
                      <tr key={`${r.编号}-${i}`}>
                        <td>{r.编号}</td>
                        <td><Badge ok={!!r.核对通过} text={r.核对通过 ? '通过' : '未过'} /></td>
                        <td>{r.票号}</td>
                        <td>{r.说明}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {tab === '机况条' && status && (
            <div className="meter-row">
              <div className="meter"><span className="k">仿真次数</span><span className="v">{status.仿真次数}</span></div>
              <div className="meter"><span className="k">综合次数</span><span className="v">{status.综合次数}</span></div>
              <div className="meter"><span className="k">演阵次数</span><span className="v">{status.演阵次数}</span></div>
              <div className="meter"><span className="k">进程异常</span><span className="v">{status.进程异常}</span></div>
              <div className="meter">
                <span className="k">当前票号</span><span className="v">{status.当前票号}</span>
              </div>
              <div className="meter">
                <span className="k">仿真器</span>
                <span className={`v ${status.仿真器就绪 ? 'ok' : 'bad'}`}>
                  {status.仿真器就绪 ? '就绪' : '未就绪'}
                </span>
              </div>
              <div className="meter">
                <span className="k">综合器</span>
                <span className={`v ${status.综合器就绪 ? 'ok' : 'bad'}`}>
                  {status.综合器就绪 ? '就绪' : '未就绪'}
                </span>
              </div>
            </div>
          )}

          {flash && <p className="flash">{flash}</p>}
        </main>
      </div>
    </div>
  )
}
