import React, { useEffect, useState } from "react";
import { Keyword, getJSON } from "../api";
import { Link, Loading, SectionTitle } from "../components";

export default function Keywords() {
  const [items, setItems] = useState<Keyword[] | null>(null);
  const [msg, setMsg] = useState("");

  useEffect(() => {
    getJSON<Keyword[]>("/api/keywords")
      .then(setItems)
      .catch((e) => setMsg(String(e)));
  }, []);

  return (
    <div className="page keywords-page">
      <div className="page-head">
        <div>
          <div className="hero-kicker">
            <span className="rule" />
            WATCHLIST
          </div>
          <h1>
            后台维护，
            <br />
            前端筛选。
          </h1>
        </div>
        <p className="page-dek">
          关键词由后台配置，参与采集过滤与事件标签；这里的词只用于浏览和筛选，
          点击即可把当前信息流切到该关键词，不会触发采集或改变后台进程。
        </p>
      </div>

      <section className="panel kw-readonly">
        <SectionTitle k={`${items?.length ?? 0} TERMS`}>观察列表</SectionTitle>
        <div className="kw-readonly-note">
          当前列表为只读。新增、停用和调整权重请在后台修改（种子在 <code>server/db.py</code>）；
          下一轮采集自然生效，不需要手动唤醒。
        </div>
        {!items && !msg && <Loading label="读取关键词" />}
        {msg && <div className="banner error">{msg}</div>}
        <div className="kw-grid">
          {items?.map((k) => (
            <Link key={k.id} to={`/feed?keyword=${encodeURIComponent(k.term)}`} className="kw-card">
              <div className="kw-card-head">
                <b>{k.term}</b>
                <span className={`kw-state ${k.enabled ? "on" : "off"}`}>{k.enabled ? "启用" : "暂停"}</span>
              </div>
              <div className="kw-card-note">{k.note || "无备注"}</div>
              <div className="kw-card-foot">
                <span className="mono">{k.hits ?? 0} 个事件</span>
                <span>筛选 →</span>
              </div>
            </Link>
          ))}
        </div>
      </section>

      <section className="panel method-panel">
        <SectionTitle k="RULES">关键词怎么用</SectionTitle>
        <div className="pipeline">
          <div>
            <span>01</span>
            <b>采集过滤</b>
            <p>通用科技源只保留命中 AI 词表或观察词的内容，官方博客与 AI 专源全量采集。</p>
          </div>
          <div>
            <span>02</span>
            <b>事件标签</b>
            <p>标题和摘要命中的词写入事件标签，用于信息流筛选，不参与可信度计算。</p>
          </div>
          <div>
            <span>03</span>
            <b>只读前端</b>
            <p>页面不写库、不触发采集；新增关键词请走后台，避免打乱循环节奏。</p>
          </div>
        </div>
      </section>
    </div>
  );
}
