import { useState, useEffect, useRef } from "react";
import { LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, Area, AreaChart } from "recharts";

// ═══════════════════════════════════════════════════════
//  心靈圖鑑 Soul Atlas — 心靈嚮導 v4.8 beta 儀表板
//  將 case_formulation.json 視覺化為用戶的「心靈地圖」
// ═══════════════════════════════════════════════════════

const DEMO_DATA = {
  case: {
    presenting_problem: "工作壓力導致的焦慮與自我懷疑，害怕在團隊中被評價",
    triggers: ["主管沒有即時回覆訊息", "會議中被點名發言", "同事之間的比較", "截止日期臨近"],
    maintaining_factors: ["逃避社交場合", "過度準備以求完美", "反覆檢查訊息是否得體"],
    protective_factors: ["穩定的伴侶關係", "規律運動習慣", "對心理學有好奇心"],
    core_beliefs: ["我不夠好", "如果犯錯，大家會看不起我", "我必須完美才會被接受"],
    coping_stances: ["過度討好", "迴避衝突", "用忙碌麻痺焦慮"],
    treatment_goals: ["降低對他人評價的敏感度", "建立內在自我價值感", "學習在不完美中行動"],
    treatment_plan: ["認知重構練習", "行為實驗：刻意犯小錯", "正念覺察訓練"],
    homework: [
      { id: "hw_001", technique: "認知紀錄表", description: "每天記錄一個自動化思考，寫下觸發情境、想法、情緒強度、替代想法",
        frequency: "每天睡前", success_criteria: "連續 5 天完成", status: "in_progress",
        next_check_question: "這幾天你有注意到哪些自動化思考嗎？", assigned_date: "2026-02-28" },
      { id: "hw_002", technique: "行為實驗", description: "刻意在會議中說一個不完美的意見，觀察實際結果",
        frequency: "本週一次", success_criteria: "完成一次並記錄", status: "assigned",
        next_check_question: "上次會議有試著分享嗎？感覺怎麼樣？", assigned_date: "2026-03-02" },
      { id: "hw_003", technique: "3分鐘呼吸空間", description: "感到焦慮時停下來做三步驟正念呼吸",
        frequency: "焦慮升起時", success_criteria: "一週至少 3 次", status: "completed",
        next_check_question: "", assigned_date: "2026-02-20" },
    ],
    formulation_narrative: "用戶的核心困擾源於「我不夠好」的深層信念，這與早期在高要求家庭中的經歷有關。面對壓力時，傾向用過度準備和討好來防禦被拒絕的恐懼，但這反而強化了「只有完美才安全」的循環。",
    sessions_count: 7,
    risk_level: "low",
    next_check: "探索「完美主義」背後的早期經驗",
    last_updated: "2026-03-04T14:30:00",
  },
  emotions: [
    { date: "2/20", emotion: "anxiety", intensity: 8 },
    { date: "2/22", emotion: "sadness", intensity: 6 },
    { date: "2/24", emotion: "anxiety", intensity: 7 },
    { date: "2/26", emotion: "hope", intensity: 5 },
    { date: "2/28", emotion: "shame", intensity: 7 },
    { date: "3/01", emotion: "anxiety", intensity: 6 },
    { date: "3/02", emotion: "hope", intensity: 6 },
    { date: "3/03", emotion: "confusion", intensity: 4 },
    { date: "3/04", emotion: "hope", intensity: 7 },
  ],
  scales: [
    { date: "2/20", phq9: 14, gad7: 16 },
    { date: "3/04", phq9: 10, gad7: 12 },
  ],
};

const EMOTION_COLORS = {
  joy: "#FFD93D", sadness: "#6B7FD7", anger: "#FF6B6B", fear: "#A78BFA",
  shame: "#F472B6", guilt: "#FB923C", hope: "#34D399", love: "#F9A8D4",
  loneliness: "#94A3B8", anxiety: "#FBBF24", numbness: "#9CA3AF", confusion: "#C084FC",
};
const EMOTION_ZH = {
  joy: "喜悅", sadness: "悲傷", anger: "憤怒", fear: "恐懼",
  shame: "羞愧", guilt: "內疚", hope: "希望", love: "愛",
  loneliness: "孤獨", anxiety: "焦慮", numbness: "麻木", confusion: "困惑",
};

const STATUS_CONFIG = {
  assigned: { icon: "📌", label: "待開始", color: "#FBBF24", bg: "#FEF3C7" },
  in_progress: { icon: "🔄", label: "進行中", color: "#3B82F6", bg: "#DBEAFE" },
  completed: { icon: "✅", label: "已完成", color: "#10B981", bg: "#D1FAE5" },
  skipped: { icon: "⏭️", label: "跳過", color: "#9CA3AF", bg: "#F3F4F6" },
};

// ── Animated entrance ──
function FadeIn({ children, delay = 0, className = "" }) {
  const [visible, setVisible] = useState(false);
  useEffect(() => { const t = setTimeout(() => setVisible(true), delay); return () => clearTimeout(t); }, [delay]);
  return (
    <div className={className} style={{
      opacity: visible ? 1 : 0, transform: visible ? "translateY(0)" : "translateY(16px)",
      transition: `opacity 0.6s ease ${delay}ms, transform 0.6s ease ${delay}ms`,
    }}>{children}</div>
  );
}

// ── Section Card ──
function Card({ title, icon, children, accent = "#8B5CF6", delay = 0 }) {
  return (
    <FadeIn delay={delay}>
      <div style={{
        background: "rgba(255,255,255,0.85)", backdropFilter: "blur(12px)",
        borderRadius: 20, padding: "28px 28px 24px", marginBottom: 20,
        boxShadow: "0 4px 24px rgba(0,0,0,0.06), 0 1px 3px rgba(0,0,0,0.04)",
        border: "1px solid rgba(255,255,255,0.6)",
        position: "relative", overflow: "hidden",
      }}>
        <div style={{
          position: "absolute", top: 0, left: 0, right: 0, height: 4,
          background: `linear-gradient(90deg, ${accent}, ${accent}88)`,
        }}/>
        <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 18 }}>
          <span style={{ fontSize: 22 }}>{icon}</span>
          <h3 style={{
            margin: 0, fontSize: 17, fontWeight: 700, color: "#1E293B",
            fontFamily: "'Noto Sans TC', 'Noto Sans SC', sans-serif",
            letterSpacing: "0.02em",
          }}>{title}</h3>
        </div>
        {children}
      </div>
    </FadeIn>
  );
}

// ── Belief Chip ──
function BeliefChip({ text, index }) {
  const colors = ["#FDE68A", "#FBCFE8", "#C7D2FE", "#A7F3D0", "#FED7AA"];
  const bg = colors[index % colors.length];
  return (
    <span style={{
      display: "inline-block", padding: "8px 16px", borderRadius: 100,
      background: bg, fontSize: 14, fontWeight: 600, color: "#334155",
      margin: "4px 6px 4px 0", lineHeight: 1.4,
      fontFamily: "'Noto Sans TC', sans-serif",
    }}>「{text}」</span>
  );
}

// ── Homework Item ──
function HomeworkItem({ hw }) {
  const cfg = STATUS_CONFIG[hw.status] || STATUS_CONFIG.assigned;
  return (
    <div style={{
      background: cfg.bg, borderRadius: 14, padding: "16px 18px", marginBottom: 10,
      border: `1.5px solid ${cfg.color}33`, display: "flex", gap: 14, alignItems: "flex-start",
    }}>
      <span style={{ fontSize: 20, flexShrink: 0, marginTop: 2 }}>{cfg.icon}</span>
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 6 }}>
          <span style={{
            fontSize: 15, fontWeight: 700, color: "#1E293B",
            fontFamily: "'Noto Sans TC', sans-serif",
          }}>{hw.technique}</span>
          <span style={{
            fontSize: 11, fontWeight: 700, color: cfg.color, background: "white",
            padding: "3px 10px", borderRadius: 100, border: `1px solid ${cfg.color}44`,
          }}>{cfg.label}</span>
        </div>
        <p style={{ margin: "6px 0 0", fontSize: 13, color: "#475569", lineHeight: 1.5 }}>{hw.description}</p>
        {hw.frequency && (
          <div style={{ marginTop: 8, display: "flex", gap: 16, flexWrap: "wrap" }}>
            <span style={{ fontSize: 12, color: "#64748B" }}>⏱️ {hw.frequency}</span>
            {hw.success_criteria && <span style={{ fontSize: 12, color: "#64748B" }}>🎯 {hw.success_criteria}</span>}
          </div>
        )}
      </div>
    </div>
  );
}

// ── Factor Tag ──
function FactorTag({ text, color, icon }) {
  return (
    <span style={{
      display: "inline-flex", alignItems: "center", gap: 5, padding: "6px 14px",
      borderRadius: 10, background: `${color}15`, border: `1px solid ${color}30`,
      fontSize: 13, color: "#334155", margin: "3px 4px 3px 0", fontWeight: 500,
    }}>
      <span style={{ fontSize: 13 }}>{icon}</span>{text}
    </span>
  );
}

// ── Custom Tooltip ──
function EmotionTooltip({ active, payload }) {
  if (!active || !payload?.length) return null;
  const d = payload[0].payload;
  const emo = EMOTION_ZH[d.emotion] || d.emotion;
  const color = EMOTION_COLORS[d.emotion] || "#94A3B8";
  return (
    <div style={{
      background: "white", borderRadius: 12, padding: "10px 14px",
      boxShadow: "0 4px 16px rgba(0,0,0,0.12)", border: "none",
    }}>
      <div style={{ fontSize: 13, fontWeight: 700, color }}>{emo}</div>
      <div style={{ fontSize: 12, color: "#64748B" }}>強度：{d.intensity}/10</div>
      <div style={{ fontSize: 11, color: "#94A3B8" }}>{d.date}</div>
    </div>
  );
}

// ═══════════════════════════════════════════════════════
//  主組件
// ═══════════════════════════════════════════════════════

export default function SoulAtlas() {
  const [data] = useState(DEMO_DATA);
  const [activeTab, setActiveTab] = useState("overview");
  const c = data.case;

  const tabs = [
    { id: "overview", label: "總覽", icon: "🗺️" },
    { id: "beliefs", label: "信念地圖", icon: "🧠" },
    { id: "homework", label: "練習任務", icon: "📝" },
    { id: "journey", label: "情緒旅程", icon: "💫" },
  ];

  const activeHw = c.homework.filter(h => h.status !== "completed");
  const completedHw = c.homework.filter(h => h.status === "completed");
  const hwProgress = c.homework.length > 0
    ? Math.round((completedHw.length / c.homework.length) * 100) : 0;

  return (
    <div style={{
      minHeight: "100vh",
      background: "linear-gradient(165deg, #FFF7ED 0%, #FDF2F8 30%, #EEF2FF 60%, #ECFDF5 100%)",
      fontFamily: "'Noto Sans TC', 'Noto Sans SC', -apple-system, sans-serif",
    }}>
      {/* Header */}
      <FadeIn>
        <div style={{
          padding: "36px 28px 20px", textAlign: "center",
          background: "linear-gradient(180deg, rgba(255,255,255,0.7) 0%, transparent 100%)",
        }}>
          <div style={{ fontSize: 36, marginBottom: 6 }}>🌿</div>
          <h1 style={{
            fontSize: 26, fontWeight: 800, color: "#1E293B", margin: "0 0 6px",
            letterSpacing: "0.08em",
          }}>我的心靈圖鑑</h1>
          <p style={{ fontSize: 13, color: "#64748B", margin: 0 }}>
            第 {c.sessions_count} 次對話 · 上次更新 {c.last_updated?.slice(0, 10)}
          </p>
        </div>
      </FadeIn>

      {/* Tabs */}
      <FadeIn delay={100}>
        <div style={{
          display: "flex", gap: 4, padding: "0 20px 16px", overflowX: "auto",
          justifyContent: "center",
        }}>
          {tabs.map(t => (
            <button key={t.id} onClick={() => setActiveTab(t.id)} style={{
              padding: "10px 18px", borderRadius: 100, border: "none", cursor: "pointer",
              fontSize: 13, fontWeight: 600, whiteSpace: "nowrap",
              fontFamily: "'Noto Sans TC', sans-serif",
              background: activeTab === t.id ? "#1E293B" : "rgba(255,255,255,0.7)",
              color: activeTab === t.id ? "white" : "#64748B",
              transition: "all 0.3s ease",
              boxShadow: activeTab === t.id ? "0 4px 12px rgba(30,41,59,0.25)" : "none",
            }}>
              {t.icon} {t.label}
            </button>
          ))}
        </div>
      </FadeIn>

      <div style={{ padding: "0 20px 40px", maxWidth: 600, margin: "0 auto" }}>

        {/* ════ 總覽 ════ */}
        {activeTab === "overview" && <>
          {/* 概念化摘要 */}
          <Card title="個案概念化" icon="📖" accent="#8B5CF6" delay={150}>
            <p style={{ fontSize: 14, color: "#475569", lineHeight: 1.8, margin: 0 }}>
              {c.formulation_narrative}
            </p>
            <div style={{
              marginTop: 16, padding: "14px 16px", borderRadius: 12,
              background: "linear-gradient(135deg, #F5F3FF, #FDF2F8)",
              border: "1px solid #E9D5FF",
            }}>
              <div style={{ fontSize: 12, fontWeight: 700, color: "#7C3AED", marginBottom: 6 }}>🎯 主訴</div>
              <div style={{ fontSize: 14, color: "#334155", lineHeight: 1.6 }}>{c.presenting_problem}</div>
            </div>
          </Card>

          {/* 快速統計 */}
          <Card title="本週快照" icon="📊" accent="#3B82F6" delay={250}>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 10 }}>
              {[
                { label: "對話次數", value: c.sessions_count, color: "#3B82F6", icon: "💬" },
                { label: "練習進度", value: `${hwProgress}%`, color: "#10B981", icon: "📝" },
                { label: "風險等級", value: c.risk_level === "low" ? "安全" : c.risk_level === "medium" ? "注意" : "警戒",
                  color: c.risk_level === "low" ? "#10B981" : c.risk_level === "medium" ? "#F59E0B" : "#EF4444", icon: "🛡️" },
              ].map((s, i) => (
                <div key={i} style={{
                  textAlign: "center", padding: "16px 8px", borderRadius: 14,
                  background: `${s.color}08`, border: `1px solid ${s.color}20`,
                }}>
                  <div style={{ fontSize: 20, marginBottom: 4 }}>{s.icon}</div>
                  <div style={{ fontSize: 22, fontWeight: 800, color: s.color }}>{s.value}</div>
                  <div style={{ fontSize: 11, color: "#64748B", marginTop: 2 }}>{s.label}</div>
                </div>
              ))}
            </div>
          </Card>

          {/* 下次探索方向 */}
          {c.next_check && (
            <Card title="下次探索方向" icon="🧭" accent="#F59E0B" delay={350}>
              <p style={{ fontSize: 14, color: "#475569", margin: 0, lineHeight: 1.6 }}>{c.next_check}</p>
            </Card>
          )}
        </>}

        {/* ════ 信念地圖 ════ */}
        {activeTab === "beliefs" && <>
          <Card title="核心信念" icon="💎" accent="#EC4899" delay={150}>
            <p style={{ fontSize: 12, color: "#94A3B8", marginBottom: 12, marginTop: 0 }}>
              這些是在對話中浮現的深層想法模式
            </p>
            <div>{c.core_beliefs.map((b, i) => <BeliefChip key={i} text={b} index={i} />)}</div>
          </Card>

          <Card title="應對姿態" icon="🎭" accent="#F59E0B" delay={250}>
            <p style={{ fontSize: 12, color: "#94A3B8", marginBottom: 12, marginTop: 0 }}>
              面對壓力時，你習慣用這些方式保護自己
            </p>
            <div>{c.coping_stances.map((s, i) => (
              <FactorTag key={i} text={s} color="#F59E0B" icon="🛡️" />
            ))}</div>
          </Card>

          <Card title="誘發 × 維持 × 保護" icon="⚡" accent="#6366F1" delay={350}>
            {c.triggers.length > 0 && (
              <div style={{ marginBottom: 14 }}>
                <div style={{ fontSize: 12, fontWeight: 700, color: "#EF4444", marginBottom: 8 }}>⚡ 誘發因子</div>
                <div>{c.triggers.map((t, i) => <FactorTag key={i} text={t} color="#EF4444" icon="💥" />)}</div>
              </div>
            )}
            {c.maintaining_factors.length > 0 && (
              <div style={{ marginBottom: 14 }}>
                <div style={{ fontSize: 12, fontWeight: 700, color: "#F59E0B", marginBottom: 8 }}>🔄 維持因子</div>
                <div>{c.maintaining_factors.map((t, i) => <FactorTag key={i} text={t} color="#F59E0B" icon="🔁" />)}</div>
              </div>
            )}
            {c.protective_factors.length > 0 && (
              <div>
                <div style={{ fontSize: 12, fontWeight: 700, color: "#10B981", marginBottom: 8 }}>💚 保護因子</div>
                <div>{c.protective_factors.map((t, i) => <FactorTag key={i} text={t} color="#10B981" icon="🌱" />)}</div>
              </div>
            )}
          </Card>

          <Card title="治療目標" icon="🎯" accent="#10B981" delay={450}>
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {c.treatment_goals.map((g, i) => (
                <div key={i} style={{
                  display: "flex", gap: 12, alignItems: "center",
                  padding: "12px 14px", borderRadius: 12,
                  background: "linear-gradient(90deg, #ECFDF5, #F0FDF4)",
                  border: "1px solid #A7F3D022",
                }}>
                  <span style={{
                    width: 28, height: 28, borderRadius: "50%", display: "flex",
                    alignItems: "center", justifyContent: "center",
                    background: "#10B981", color: "white", fontSize: 13, fontWeight: 800, flexShrink: 0,
                  }}>{i + 1}</span>
                  <span style={{ fontSize: 14, color: "#334155", fontWeight: 500 }}>{g}</span>
                </div>
              ))}
            </div>
          </Card>
        </>}

        {/* ════ 練習任務 ════ */}
        {activeTab === "homework" && <>
          {/* Progress Ring */}
          <Card title="練習進度" icon="🏆" accent="#10B981" delay={150}>
            <div style={{ display: "flex", alignItems: "center", gap: 24, justifyContent: "center", padding: "10px 0" }}>
              <div style={{ position: "relative", width: 90, height: 90 }}>
                <svg width="90" height="90" viewBox="0 0 90 90">
                  <circle cx="45" cy="45" r="38" fill="none" stroke="#E2E8F0" strokeWidth="8" />
                  <circle cx="45" cy="45" r="38" fill="none" stroke="#10B981" strokeWidth="8"
                    strokeDasharray={`${hwProgress * 2.39} ${238.76 - hwProgress * 2.39}`}
                    strokeDashoffset="59.69" strokeLinecap="round"
                    style={{ transition: "stroke-dasharray 1s ease" }} />
                </svg>
                <div style={{
                  position: "absolute", inset: 0, display: "flex", flexDirection: "column",
                  alignItems: "center", justifyContent: "center",
                }}>
                  <span style={{ fontSize: 22, fontWeight: 800, color: "#10B981" }}>{hwProgress}%</span>
                </div>
              </div>
              <div>
                <div style={{ fontSize: 14, color: "#64748B" }}>
                  <b style={{ color: "#10B981" }}>{completedHw.length}</b> / {c.homework.length} 完成
                </div>
                <div style={{ fontSize: 12, color: "#94A3B8", marginTop: 4 }}>
                  {activeHw.length} 項進行中
                </div>
              </div>
            </div>
          </Card>

          {activeHw.length > 0 && (
            <Card title="進行中的練習" icon="🔥" accent="#F59E0B" delay={250}>
              {activeHw.map(hw => <HomeworkItem key={hw.id} hw={hw} />)}
            </Card>
          )}

          {completedHw.length > 0 && (
            <Card title="已完成" icon="🎉" accent="#10B981" delay={350}>
              {completedHw.map(hw => <HomeworkItem key={hw.id} hw={hw} />)}
            </Card>
          )}
        </>}

        {/* ════ 情緒旅程 ════ */}
        {activeTab === "journey" && <>
          <Card title="情緒波動圖" icon="📈" accent="#6366F1" delay={150}>
            <div style={{ width: "100%", height: 220 }}>
              <ResponsiveContainer>
                <AreaChart data={data.emotions} margin={{ top: 10, right: 10, left: -20, bottom: 0 }}>
                  <defs>
                    <linearGradient id="grad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#8B5CF6" stopOpacity={0.3} />
                      <stop offset="95%" stopColor="#8B5CF6" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <XAxis dataKey="date" tick={{ fontSize: 11, fill: "#94A3B8" }} axisLine={false} tickLine={false} />
                  <YAxis domain={[0, 10]} tick={{ fontSize: 11, fill: "#94A3B8" }} axisLine={false} tickLine={false} />
                  <Tooltip content={<EmotionTooltip />} />
                  <Area type="monotone" dataKey="intensity" stroke="#8B5CF6" strokeWidth={2.5}
                    fill="url(#grad)" dot={{ r: 5, fill: "#8B5CF6", strokeWidth: 2, stroke: "white" }}
                    activeDot={{ r: 7, fill: "#8B5CF6", stroke: "white", strokeWidth: 3 }} />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          </Card>

          <Card title="情緒調色盤" icon="🎨" accent="#EC4899" delay={250}>
            <p style={{ fontSize: 12, color: "#94A3B8", marginBottom: 14, marginTop: 0 }}>
              對話中出現的情緒分佈
            </p>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
              {Object.entries(
                data.emotions.reduce((acc, e) => { acc[e.emotion] = (acc[e.emotion] || 0) + 1; return acc; }, {})
              ).sort((a, b) => b[1] - a[1]).map(([emo, count]) => (
                <div key={emo} style={{
                  display: "flex", alignItems: "center", gap: 8,
                  padding: "8px 14px", borderRadius: 12,
                  background: `${EMOTION_COLORS[emo] || "#94A3B8"}20`,
                  border: `1.5px solid ${EMOTION_COLORS[emo] || "#94A3B8"}40`,
                }}>
                  <div style={{
                    width: 10, height: 10, borderRadius: "50%",
                    background: EMOTION_COLORS[emo] || "#94A3B8",
                  }} />
                  <span style={{ fontSize: 13, fontWeight: 600, color: "#334155" }}>
                    {EMOTION_ZH[emo] || emo}
                  </span>
                  <span style={{ fontSize: 12, color: "#94A3B8", fontWeight: 700 }}>×{count}</span>
                </div>
              ))}
            </div>
          </Card>

          {data.scales.length >= 2 && (
            <Card title="量表趨勢" icon="📋" accent="#3B82F6" delay={350}>
              <div style={{ display: "flex", gap: 16, justifyContent: "center" }}>
                {[
                  { key: "phq9", label: "PHQ-9 (憂鬱)", max: 27, color: "#6366F1" },
                  { key: "gad7", label: "GAD-7 (焦慮)", max: 21, color: "#F59E0B" },
                ].map(sc => {
                  const first = data.scales[0][sc.key];
                  const last = data.scales[data.scales.length - 1][sc.key];
                  const diff = last - first;
                  return (
                    <div key={sc.key} style={{
                      flex: 1, textAlign: "center", padding: "16px 12px", borderRadius: 14,
                      background: `${sc.color}08`, border: `1px solid ${sc.color}20`,
                    }}>
                      <div style={{ fontSize: 12, color: "#64748B", fontWeight: 600, marginBottom: 4 }}>{sc.label}</div>
                      <div style={{ fontSize: 28, fontWeight: 800, color: sc.color }}>{last}</div>
                      <div style={{ fontSize: 12, color: diff <= 0 ? "#10B981" : "#EF4444", fontWeight: 700 }}>
                        {diff <= 0 ? "↓" : "↑"} {Math.abs(diff)} 分
                      </div>
                    </div>
                  );
                })}
              </div>
            </Card>
          )}
        </>}
      </div>

      {/* Footer */}
      <div style={{ textAlign: "center", padding: "20px 0 40px", fontSize: 12, color: "#CBD5E1" }}>
        心靈嚮導 v4.8 beta · 此資料僅供個人成長參考，不構成醫療建議
      </div>
    </div>
  );
}
