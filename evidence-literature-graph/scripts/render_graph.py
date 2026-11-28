#!/usr/bin/env python3
"""Render a checked literature graph as a standalone, offline interactive HTML view."""
import argparse
import json
from pathlib import Path
import sys


PAGE = r'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>文献证据图谱</title>
<style>
:root{font-family:"Microsoft YaHei","PingFang SC",system-ui,sans-serif;color:#17263d;background:#f1f5fa}
body{margin:0}header{padding:22px 30px 15px;background:#fff;border-bottom:1px solid #dfe6ef}
h1{font-size:22px;margin:0 0 6px}.sub{font-size:13px;color:#5d6b80;margin:0;line-height:1.6}
main{display:grid;grid-template-columns:minmax(0,1fr) 370px;gap:16px;padding:16px;max-width:1600px;margin:auto}
.card{background:#fff;border:1px solid #dfe6ef;border-radius:14px;box-shadow:0 4px 18px #253b5910}
.canvas{min-width:0;overflow:auto}svg{width:100%;min-width:700px;height:auto;display:block}
.side{padding:20px;max-height:calc(100vh - 145px);overflow:auto}h2{font-size:17px;margin:0 0 12px}h3{font-size:14px;margin:18px 0 6px}
.muted{color:#627187;font-size:13px;line-height:1.65}.detail{font-size:13px;line-height:1.7;white-space:pre-wrap;overflow-wrap:anywhere}
input{box-sizing:border-box;width:100%;padding:10px 12px;border:1px solid #cad6e4;border-radius:8px;font-size:14px}
.legend{display:flex;gap:18px;margin-top:12px;flex-wrap:wrap;font-size:12px;color:#5c6a7e}.swatch{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:5px}
.node{cursor:pointer}.node:focus rect,.node:hover rect{stroke:#152f51;stroke-width:3}.node text{pointer-events:none}
.edge{cursor:pointer;stroke:#8397ad;stroke-width:2;fill:none}.edge:hover{stroke:#da7b38;stroke-width:4}.edge-label{font-size:12px;fill:#61728a;pointer-events:none}
@media(max-width:900px){main{grid-template-columns:1fr}.side{max-height:none}.canvas{min-height:420px}header{padding:18px}}
</style></head><body>
<header><h1>文献证据图谱</h1><p class="sub" id="summary"></p><div class="legend"><span><i class="swatch" style="background:#dcefff"></i>通用概念</span><span><i class="swatch" style="background:#ffedd8"></i>论文中的具体实例</span><span>点击节点或连线查看证据 · 箭头表示关系方向</span></div></header>
<main><div class="card canvas"><svg id="view" viewBox="0 0 1400 920" aria-label="文献关系图谱"></svg></div>
<aside class="card side"><h2>查看证据</h2><input id="search" placeholder="搜索节点名称或别名" aria-label="搜索节点"><p class="muted" id="help">点击图中的节点或连线，查看实体、关系、来源和原文摘录。搜索只高亮节点。</p><div class="detail" id="details"></div></aside></main>
<script type="application/json" id="graph-data">__GRAPH_JSON__</script>
<script>
(()=>{'use strict';const payload=JSON.parse(document.getElementById('graph-data').textContent),g=payload.graph,a=payload.audit;
const ns='http://www.w3.org/2000/svg',svg=document.getElementById('view'),details=document.getElementById('details');
const nodes=g.nodes.filter(n=>a.node_eligible[n.id]),index=Object.fromEntries(nodes.map(n=>[n.id,n]));
const edges=g.edges.filter(e=>a.edge_eligible[e.id]&&index[e.subject]&&index[e.object]);
const el=(tag,attrs={})=>{const n=document.createElementNS(ns,tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));return n};
const title=(parent,value)=>{const t=el('title');t.textContent=value;parent.appendChild(t)};
const sources=Object.fromEntries(g.sources.map(s=>[s.id,s]));
const formatEvidence=(e)=>{const s=sources[e.source_id]||{};const loc=e.paragraph_id?'段落 '+e.paragraph_id:e.page?'PDF 第 '+e.page+' 页 · '+(e.block_id||''):(e.block_id||'位置未记录');return [e.source_id+' · '+(s.title||s.source_name||'来源未命名'),loc,e.surface?'原文名称：'+e.surface:'',e.role?'证据类型：'+e.role:'','摘录：'+(e.quote||'未记录')].filter(Boolean).join('\n')};
const showNode=n=>{details.textContent=[n.label,'编号：'+n.id,'类型：'+n.type,'范围：'+n.scope,n.instance_source_id?'所属论文：'+n.instance_source_id:'','别名：'+((n.aliases||[]).join(' / ')||'无'),'','来源证据',...(n.mentions||[]).map(formatEvidence)].filter((v,i)=>v!==''||i===5).join('\n\n')};
const showEdge=e=>{details.textContent=[index[e.subject].label+'  →  '+index[e.object].label,'关系：'+e.relation+(e.relation_detail?' · '+e.relation_detail:''),'方向：'+e.polarity,'状态：'+e.status,'条件：'+JSON.stringify(e.conditions||{},null,2),'置信依据：'+((e.confidence||{}).basis||'未记录'),'','来源证据',...(e.evidence||[]).map(formatEvidence)].join('\n\n')};
document.getElementById('summary').textContent='展示 '+nodes.length+' 个可查询实体、'+edges.length+' 条可查询关系；省略 '+(g.edges.length-edges.length)+' 条待复核关系。原文匹配不等于科学结论已被独立证实。';
const defs=el('defs'),marker=el('marker',{id:'arrow',viewBox:'0 0 10 10',refX:9,refY:5,markerWidth:7,markerHeight:7,orient:'auto-start-reverse'}),arrow=el('path',{d:'M 0 0 L 10 5 L 0 10 z',fill:'#8397ad'});marker.appendChild(arrow);defs.appendChild(marker);svg.appendChild(defs);
if(!nodes.length){const t=el('text',{x:700,y:450,'text-anchor':'middle',fill:'#65758b'});t.textContent='暂无通过检查的实体';svg.appendChild(t);return}
const degree=Object.fromEntries(nodes.map(n=>[n.id,0]));for(const e of edges){degree[e.subject]++;degree[e.object]++}
const ordered=[...nodes].sort((x,y)=>degree[y.id]-degree[x.id]||x.id.localeCompare(y.id));const pos={};
pos[ordered[0].id]={x:700,y:450};const rest=ordered.slice(1);rest.forEach((n,i)=>{const angle=2*Math.PI*i/Math.max(rest.length,1)-Math.PI/2;pos[n.id]={x:700+525*Math.cos(angle),y:450+325*Math.sin(angle)}});
const pairs={};for(const e of edges){const key=[e.subject,e.object].sort().join('|');(pairs[key]||(pairs[key]=[])).push(e)}
for(const e of edges){const s=pos[e.subject],t=pos[e.object];if(!s||!t)continue;const dx=t.x-s.x,dy=t.y-s.y,dist=Math.max(Math.hypot(dx,dy),1),ux=dx/dist,uy=dy/dist;
const start={x:s.x+ux*75,y:s.y+uy*29},end={x:t.x-ux*75,y:t.y-uy*29};const group=pairs[[e.subject,e.object].sort().join('|')],offset=(group.indexOf(e)-(group.length-1)/2)*38;
const mid={x:(start.x+end.x)/2-uy*offset,y:(start.y+end.y)/2+ux*offset};
const path=el('path',{d:`M ${start.x} ${start.y} Q ${mid.x} ${mid.y} ${end.x} ${end.y}`,class:'edge','marker-end':'url(#arrow)',tabindex:'0',role:'button'});
title(path,(index[e.subject].label+' → '+index[e.object].label+' · '+e.relation));path.addEventListener('click',()=>showEdge(e));path.addEventListener('keydown',ev=>{if(ev.key==='Enter'||ev.key===' ')showEdge(e)});svg.appendChild(path);
const label=el('text',{x:mid.x,y:mid.y-5,'text-anchor':'middle',class:'edge-label'});label.textContent=e.relation;svg.appendChild(label)}
for(const n of ordered){const p=pos[n.id],group=el('g',{class:'node',tabindex:'0',role:'button','aria-label':n.label});group.dataset.search=[n.label,...(n.aliases||[]),n.id].join(' ').toLocaleLowerCase();
const rect=el('rect',{x:p.x-75,y:p.y-27,width:150,height:54,rx:12,fill:n.scope==='source_instance'?'#ffedd8':'#dcefff',stroke:n.scope==='source_instance'?'#dd9b57':'#72a4d0','stroke-width':1.5});group.appendChild(rect);
const caption=el('text',{x:p.x,y:p.y-3,'text-anchor':'middle','font-size':13,fill:'#183552'});const label=n.label.length>17?n.label.slice(0,16)+'…':n.label;caption.textContent=label;group.appendChild(caption);
const id=el('text',{x:p.x,y:p.y+16,'text-anchor':'middle','font-size':10,fill:'#688199'});id.textContent=n.id;group.appendChild(id);title(group,n.label);group.addEventListener('click',()=>showNode(n));group.addEventListener('keydown',ev=>{if(ev.key==='Enter'||ev.key===' ')showNode(n)});svg.appendChild(group)}
document.getElementById('search').addEventListener('input',ev=>{const needle=ev.target.value.trim().toLocaleLowerCase();for(const n of svg.querySelectorAll('.node'))n.style.opacity=!needle||n.dataset.search.includes(needle)?'1':'0.22'});
})();</script></body></html>'''


def render(graph, audit):
    data = json.dumps({'graph': graph, 'audit': audit}, ensure_ascii=True).replace('<', '\\u003c').replace('>', '\\u003e')
    return PAGE.replace('__GRAPH_JSON__', data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('graph', type=Path)
    parser.add_argument('audit', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.out.resolve() in (args.graph.resolve(), args.audit.resolve()):
            raise ValueError('Output must not overwrite an input.')
        graph = json.loads(args.graph.read_text(encoding='utf-8'))
        report = json.loads(args.audit.read_text(encoding='utf-8'))
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(render(graph, report), encoding='utf-8')
    except (ValueError, OSError, UnicodeError, TypeError) as exc:
        sys.exit(f'Graph rendering failed: {exc}')
    print(f'Created offline interactive graph: {args.out}')


if __name__ == '__main__':
    main()
