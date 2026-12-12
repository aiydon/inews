import React, { useEffect, useState } from "react";
import { Keyword, getJSON, sendJSON } from "../api";
import { Loading, SectionTitle } from "../components";

export default function Keywords() {
  const [items, setItems] = useState<Keyword[] | null>(null);
  const [term, setTerm] = useState("");
  const [note, setNote] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);

  async function load() {
    setItems(await getJSON<Keyword[]>("/api/keywords"));
  }

  useEffect(() => {
    load().catch((e) => setMsg(String(e)));
  }, []);

  async function add(e: React.FormEvent) {
    e.preventDefault();
    if (!term.trim()) return;
    setBusy(true);
    try {
      await sendJSON("/api/keywords", "POST", { term: term.trim(), note });
      setTerm("");
      setNote("");
      setMsg("已添加并排入采集队列；知乎 / HN / GitHub 会按新关键词检索。");
      await load();
    } catch (err) {
      setMsg("添加失败：关键词可能已存在");
    } finally {
      setBusy(false);
    }
  }

  async function toggle(k: Keyword) {
    await sendJSON(`/api/keywords/${k.id}`, "PATCH", { enabled: !k.enabled });
    await load();
  }

  async function remove(k: Keyword) {
    await sendJSON(`/api/keywords/${k.id}`, "DELETE");
    await load();
  }

  return (
    <div className="page keywords-page">
      <div className="page-head">
        <div>
          <div className="hero-kicker">
            <span className="rule" />
            WATCHLIST
          </div>
          <h1>
            你关心什么，
            <br />
            就采什么。
          </h1>
        </div>
        <p className="page-dek">
          关键词驱动非专业信源的过滤（IT之家、知乎、HN、GitHub）。核心 AI 源始终全量采集；
          新增关键词会立即唤醒后台，对知乎与 GitHub 做一次定向检索。
        </p>
      </div>

      <div className="kw-layout">
        <section className="panel">
          <SectionTitle k="ADD">新增关键词</SectionTitle>
          <form className="kw-form" onSubmit={add}>
            <input
              value={term}
              onChange={(e) => setTerm(e.target.value)}
              placeholder="例如：扩散模型 / 世界模型 / 人形机器人"
              maxLength={40}
              aria-label="关键词"
            />
            <input
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="备注（可选）"
              maxLength={40}
              aria-label="备注"
            />
            <button className="btn" disabled={busy || !term.trim()}>
              {busy ? "添加中…" : "加入观察"}
            </button>
          </form>
          {msg && <div className="run-msg">{msg}</div>}
          <div className="kw-hint">
            关键词会参与：标题/摘要过滤、知乎搜索、事件标签匹配。删除不会移除已入库事件。
          </div>
        </section>

        <section className="panel">
          <SectionTitle k={`${items?.length ?? 0} TERMS`}>观察列表</SectionTitle>
          {!items && <Loading label="读取关键词" />}
          <div className="kw-list">
            {items?.map((k) => (
              <div key={k.id} className={`kw-row ${k.enabled ? "" : "off"}`}>
                <button
                  className={`switch ${k.enabled ? "on" : ""}`}
                  onClick={() => toggle(k)}
                  aria-label={k.enabled ? "停用" : "启用"}
                >
                  <span />
                </button>
                <div className="kw-row-main">
                  <b>{k.term}</b>
                  <span>{k.note || "无备注"}</span>
                </div>
                <span className="kw-hits mono">{k.hits ?? 0} 个事件</span>
                <button className="btn-ghost danger" onClick={() => remove(k)}>
                  删除
                </button>
              </div>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
}
