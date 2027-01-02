"""Carry the supplied company UI into an isolated, explicitly local frontend experience.

Usage: .venv/Scripts/python.exe scripts/build_company_interface.py path/to/source.html
The Settings and external DPCO implementations are deliberately removed.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
source = Path(sys.argv[1]).read_text(encoding="utf-8")


def remove_functions(text, names):
    matches = list(re.finditer(r"^    function (\w+)\(", text, re.M))
    for index in range(len(matches)-1, -1, -1):
        match = matches[index]
        if match.group(1) in names:
            end = matches[index+1].start() if index+1 < len(matches) else len(text)
            text = text[:match.start()] + text[end:]
    return text


# These two areas remain provided by the existing application, never by this HTML.
start = source.index("    function openDpcoPortfolioPicker()")
end = source.index("    function renderOverview()")
source = source[:start] + source[end:]
start = source.index("    function renderSettings()")
end = source.index("    function renderHelp()")
source = source[:start] + source[end:]
source = re.sub(r'  <script src="https://cdn.tailwindcss.com"></script>', '<link rel="stylesheet" href="/workflow-ui/company.css" />', source)
source = re.sub(r"  <script>\s*tailwind.config = .*?</script>", "", source, count=1, flags=re.S)
# No HR feature, including in onboarding, schedules, profiles or reference tables.
source = "\n".join(line for line in source.splitlines() if not re.search(r"HRIS|payroll|Joiner / mover / leaver", line, re.I))
source = source.replace("'AWS (Read-Only + Security Hub/Config)', 'GitHub', 'Google Workspace'", "'AWS (Read-Only + Security Hub/Config)'")
source = source.replace("Drop a file here or click to browse", "Drop files here or click to browse")
source = source.replace("onclick=\"${isBulk ? 'stageSampleBulk()' : 'stageSampleSingle()'}\"", 'onclick="chooseLocalFiles()" ondragover="event.preventDefault()" ondrop="event.preventDefault(); stageLocalFiles(event.dataTransfer.files)" role="button" tabindex="0" onkeydown="if(event.key===\'Enter\'||event.key===\' \'){event.preventDefault();chooseLocalFiles()}"')
source = source.replace("Automatically hashed &amp; scanned by AI Pre-Check", "Local file staging · backend processing available in connected workspace")
source = source.replace("${isBulk ? 'Click to quick-stage 6 sample bulk files' : 'Click to quick-stage a sample PDF file'}", "Choose your own files · stored in this page only")
source = source.replace('            ${hasFiles ? `', '''            <button type="button" onclick="${isBulk ? 'stageSampleBulk()' : 'stageSampleSingle()'}" class="text-[12px] text-[#2E7D5D] underline">Try the example ${isBulk ? 'bulk results' : 'document review'} instead</button>
            ${hasFiles ? `''')
source = source.replace("Run AI Pre-Check &amp; Scan ${hasFiles", "Review Pre-Check Flow ${hasFiles")
source = source.replace("'Awaiting DPO Signature'", "'Awaiting draft attestation'")
source = source.replace("Receipt PDF", "Draft receipt")
source = source.replace("Live Signature Preview", "Signature appearance preview")
source = source.replace('Quarantined (Action Required)','Flagged for review (Action Required)')
source = source.replace('Quarantined','Flagged for review').replace('quarantined','flagged for review')
source = source.replace('Saved on this device','Saved for this session').replace('saved in this browser','saved for this browser session')
source = source.replace('localStorage.', 'uiDraftStorage.')
# Drafts are supplied by the parent through a narrow message bridge; the frame
# still has no same-origin storage or session-cookie access.
source=source.replace('    const state = {', '''    const uiDrafts = {};
    const uiDraftStorage = {getItem:key=>uiDrafts[key]||null,setItem:(key,value)=>{uiDrafts[key]=value;hostAction('draft',{key,value});}};
    const state = {''',1)
# Keep the bulk queue's primary action visible while its staged files scroll.
upload_start=source.index('    function renderUploadModal()')
upload_end=source.index('    function runAiPreCheck()')
upload=source[upload_start:upload_end]
button=re.search(r'            <button type="button" \$\{!hasFiles[\s\S]*?</button>',upload)
if button:
    primary=button.group(0)
    upload=upload[:button.start()]+upload[button.end():]
    upload=upload.replace('        </div>\n      `);','          <footer class="p-4 border-t border-[#E5E7EB] bg-white">'+primary+'</footer>\n        </div>\n      `);')
source=source[:upload_start]+upload+source[upload_end:]
# Replace the source's decorative pagination with actual client-side pagination.
controls_start=source.index('    function renderControls()')
controls_end=source.index('    function handleControlSearch(')
controls=source[controls_start:controls_end].replace('const filtered = state.controls.filter(', 'const matching = state.controls.filter(')
controls=controls.replace('      return `', '''      const pageCount=Math.max(1,Math.ceil(matching.length/6));
      state.currentPage=Math.min(Math.max(1,state.currentPage),pageCount);
      const filtered=matching.slice((state.currentPage-1)*6,state.currentPage*6);
      return `''',1)
pagination='''<span>Page ${state.currentPage} of ${pageCount} · ${matching.length} controls</span>
              <div class="flex items-center gap-2"><button ${state.currentPage===1?'disabled':''} onclick="state.currentPage--;renderAll()" class="border rounded-lg px-3 py-2">Prev</button>${Array.from({length:pageCount},(_,i)=>`<button aria-current="${state.currentPage===i+1?'page':'false'}" onclick="state.currentPage=${i+1};renderAll()" class="border rounded-lg px-3 py-2 ${state.currentPage===i+1?'bg-brand text-white':''}">${i+1}</button>`).join('')}<button ${state.currentPage===pageCount?'disabled':''} onclick="state.currentPage++;renderAll()" class="border rounded-lg px-3 py-2">Next</button></div>
              <label class="flex items-center gap-2">Go to page<select aria-label="Control page" onchange="state.currentPage=Number(this.value);renderAll()" class="border rounded-lg px-2 py-1">${Array.from({length:pageCount},(_,i)=>`<option ${state.currentPage===i+1?'selected':''}>${i+1}</option>`).join('')}</select></label>'''
controls=re.sub(r'<span>Page 1 of 16</span>[\s\S]*?</select>\s*</div>',pagination,controls,count=1)
source=source[:controls_start]+controls+source[controls_end:]
source=source.replace('      state.controlSearch = val;', '      state.currentPage=1; state.controlSearch = val;')
source=source.replace("currentPage: 4,", "currentPage: 1,")

bridge = r'''
    // Host bridge exposes only fixed navigation actions. This frame receives no session or API keys.
    function hostAction(action, value) { window.parent.postMessage({channel:'compliaid-company-ui',action,value}, '*'); }
    const initialView = new URLSearchParams(location.hash.slice(1)).get('view') || 'overview';
    const companyViews = new Set(['overview','workflow','controls','security','integrations','strategy','radar','vault','remediation','dpco','help']);
    const sourceNavigate = navigate;
    navigate = function(view) {
      if(view==='settings') return hostAction('protected','settings');
      if(!companyViews.has(view)) return;
      state.portal='client'; sourceNavigate(view); hostAction('view',view);
    };
    switchPortal = function(portal) { if(portal==='dpco') hostAction('protected','dpco'); };
    togglePortalMode = function() { hostAction('protected','dpco'); };
    function renderSettings() { return ''; }
    function renderDpcoSettings() { return ''; }
    function renderDpcoHelp() { return ''; }
    const sourceIntegrationWizard = openIntegrationWizard;
    openIntegrationWizard = function(name) {
      if(!name.startsWith('AWS')) return showToast('Coming soon. AWS is the only supported provider.', 'info');
      sourceIntegrationWizard(name);
    };
    // Do not claim a frontend authorization or dispatch is a real provider grant or email.
    connectorNext = function() {
      if(connectorDemo.step===2 && !connectorDemo.selectedAssets.length) return showToast('Select at least one asset.', 'warning');
      if(connectorDemo.step<6) { connectorDemo.step++; renderIntegrationWizard(); return; }
      closeIntegrationWizard(); showToast('Connection design reviewed. Use connected workspace for real AWS authorization.', 'info');
    };
    syncAwsReadOnly = function() { hostAction('connected','integrations'); };
    runEvidenceCollection = function() { hostAction('connected','integrations'); };
    runAllEasmChecks = function() { hostAction('connected','security'); };
    toggleDomainAuthorization = function() { openAssetClaim(); };
    transmitToDpco = function() {
      if(!state.dpcoStage1Signed) return showToast('Complete the draft internal attestation first.', 'warning');
      showModal(`<section class="bg-white rounded-2xl p-6 max-w-lg w-full"><h2 class="text-lg font-semibold">Transmission review</h2><p class="text-sm text-gray-600 my-4">Your draft contains ${state.dpcoSelectedDocIds.length} selected example documents. No invitation or certificate has been issued. Open the connected audit pack to send actual approved records.</p><div class="flex gap-3"><button onclick="closeModal()" class="border rounded-xl p-3">Keep editing</button><button onclick="hostAction('connected','dpco')" class="bg-brand text-white rounded-xl p-3">Open connected audit pack</button></div></section>`);
    };
    const renderOriginalIntegrations = renderIntegrationCenter;
    renderIntegrationCenter = function() {
      let html=renderOriginalIntegrations();
      html=html.replace(/Prototype mode:[\s\S]*?secure secret storage\./, 'Frontend interaction preview. AWS has a separate live setup; all other providers are coming soon. Sample records are not your workspace data.');
      return html;
    };
    function chooseLocalFiles() {
      const input=document.createElement('input'); input.type='file';input.multiple=state.uploadTab==='bulk';
      input.accept='.pdf,.docx,.xlsx,.csv,.json,.png,.jpg,.jpeg,.txt';
      input.onchange=()=>stageLocalFiles(input.files);input.click();
    }
    const localFiles = new Map();
    async function stageLocalFiles(files) {
      const values=Array.from(files || []);if(!values.length)return;
      const selected=state.uploadTab==='bulk'?values.slice(0,30):values.slice(0,1);
      const staged=[];
      for(const file of selected) {
        if(file.size>5*1024*1024){showToast('Each file must be at most 5 MiB.', 'warning');continue;}
        const id='local-'+crypto.randomUUID();localFiles.set(id,file);
        const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await file.arrayBuffer()))).map(n=>n.toString(16).padStart(2,'0')).join('');
        staged.push({id,name:escapeHtml(file.name),controlId:state.uploadTargetControl,local:true,hash});
      }
      state.stagedFiles=staged;renderUploadModal();
    }
    const originalPreCheck=runAiPreCheck;
    runAiPreCheck=function() {
      if(!state.stagedFiles.some(f=>f.local))return originalPreCheck();
      showModal(`<section class="bg-white rounded-2xl p-6 max-w-2xl w-full max-h-[85vh] overflow-auto"><h2 class="text-lg font-semibold">Evidence pre-check</h2><p class="text-sm text-gray-600 my-3">Your files are staged locally. Fingerprints are calculated in your browser; extraction and AI review have not run.</p>${state.stagedFiles.map(f=>`<article class="border rounded-xl p-4 my-3"><strong class="text-sm">${f.name}</strong><p class="text-xs text-gray-500 my-2">${escapeHtml(f.controlId)} · ${escapeHtml(state.uploadPeriod)}</p><p class="text-[10px] break-all">SHA-256: ${f.hash}</p><span class="inline-flex text-xs bg-amber-50 text-amber-800 rounded-lg p-2 mt-3">Waiting for backend processing</span></article>`).join('')}<div class="flex gap-3 mt-5"><button onclick="renderUploadModal()" class="border rounded-xl p-3">Back to staged files</button><button onclick="hostAction('connected','vault')" class="bg-brand text-white rounded-xl p-3">Open real upload</button></div></section>`);
    };
    function openAssetClaim() {
      showModal(`<form onsubmit="event.preventDefault();saveAssetDraft(this)" class="bg-white rounded-2xl p-6 max-w-lg w-full space-y-4"><h2 class="text-lg font-semibold">Claim a domain or asset</h2><p class="text-sm text-gray-600">Prepare the asset scope here. Ownership verification runs in the connected workspace.</p><label class="block text-sm">Asset type<select name="kind" class="block border rounded-lg p-2 w-full mt-1"><option>Public domain</option><option>AWS account</option></select></label><label class="block text-sm">Domain or account ID<input required name="identifier" maxlength="253" class="block border rounded-lg p-2 w-full mt-1" placeholder="app.example.com"/></label><label class="block text-sm">Business purpose<input required name="purpose" maxlength="200" class="block border rounded-lg p-2 w-full mt-1"/></label><label class="block text-sm">Business impact<select name="impact" class="block border rounded-lg p-2 w-full mt-1"><option>Unknown</option><option>Low</option><option>Medium</option><option>High</option><option>Critical</option></select></label><div class="flex flex-wrap gap-2"><button type="button" onclick="closeModal()" class="border rounded-xl p-3">Cancel</button><button class="bg-brand text-white rounded-xl p-3">Save local draft</button><button type="button" onclick="hostAction('connected','security')" class="border rounded-xl p-3">Verify ownership</button></div></form>`);
    }
    function saveAssetDraft(form) {
      const data=new FormData(form);
      state.easmAssets.unshift({id:'draft-'+Date.now(),host:escapeHtml(data.get('identifier')),role:escapeHtml(data.get('purpose')),type:escapeHtml(data.get('kind')),dnsStatus:'Not checked',tlsStatus:'Not checked',httpStatus:'Not checked',exposure:'Not assessed',notes:'Local draft · ownership not verified · '+escapeHtml(data.get('impact'))+' declared business impact',lastChecked:'Never',linkedControl:'Not linked'});
      closeModal();renderAll();showToast('Asset draft added locally. Verify ownership before monitoring.','info');
    }
    const originalSecurity=renderSecurityPosture;
    renderSecurityPosture=function(){return `<div class="flex justify-end mb-4"><button onclick="openAssetClaim()" class="bg-brand text-white rounded-xl px-4 py-2 text-sm">Claim domain or asset</button></div>`+originalSecurity();};
    // Coming-soon providers cannot be enabled or presented as connected by this UI.
    const originalRenderAll=renderAll;
    renderAll=function(){
      state.integrations.forEach(item=>{item.connected=false;item.maturity=item.name.startsWith('AWS')?'Live setup available':'Coming soon';});
      originalRenderAll();
      document.querySelectorAll('[onclick]').forEach(button=>{
        const action=button.getAttribute('onclick')||'';
        if(/(?:openIntegrationWizard|toggleIntegration)\(/.test(action)&&!action.includes('AWS')){button.disabled=true;button.textContent='Coming soon';button.setAttribute('aria-disabled','true');}
      });
      const main=document.getElementById('mainContent');
      if(main&&state.activeView==='integrations')main.insertAdjacentHTML('afterbegin','<button onclick="hostAction(\'connected\',\'integrations\')" class="mb-4 border border-brand text-brand rounded-xl px-4 py-2 text-sm">Open live AWS setup →</button>');
    };
    const originalOnboarding=renderOnboarding;
    renderOnboarding=function(){originalOnboarding();document.querySelectorAll('input[onchange]').forEach(input=>{const action=input.getAttribute('onchange')||'';if(action.includes('toggleOnboardingIntegration')&&!action.includes('AWS')){input.disabled=true;input.checked=false;input.closest('label')?.insertAdjacentHTML('beforeend','<small class="text-xs text-gray-500">Coming soon</small>');}});};
    function initializeWorkspace() {
      state.portal='client';state.activeView=companyViews.has(initialView)?initialView:'overview';
      state.evidenceSchedules=state.evidenceSchedules.filter(s=>s.connector.startsWith('AWS')).map(s=>({...s,enabled:false,lastRun:'Not run',nextRun:'Not scheduled'}));
      state.evidenceRunHistory=[];
      state.awsConnection={...state.awsConnection,status:'Not connected',accountValidated:false,roleValidated:false,lastSync:'Not run'};
      state.domainAuthorization={status:'Ownership not verified',method:'DNS TXT',token:'Generated during connected setup',verifiedAt:'Not verified'};
      onboarding.data.selectedIntegrations=['AWS (Read-Only + Security Hub/Config)'];
      renderAll();hostAction('ready',state.activeView);
    }
    // Modal semantics, focus containment and Escape work across every carried-over dialog.
    let previousFocus=null;
    const originalShowModal=showModal;
    showModal=function(html){previousFocus=document.activeElement;originalShowModal(html);const root=document.getElementById('modalRoot');const dialog=root?.firstElementChild;if(dialog){dialog.setAttribute('role','dialog');dialog.setAttribute('aria-modal','true');dialog.setAttribute('tabindex','-1');dialog.setAttribute('aria-label',dialog.querySelector('h2,h3')?.textContent||'Workspace dialog');dialog.focus();}};
    const originalCloseModal=closeModal;
    closeModal=function(){originalCloseModal();previousFocus?.focus?.();};
    const originalOpenDrawer=openControlDrawer;
    openControlDrawer=function(id){previousFocus=document.activeElement;originalOpenDrawer(id);const drawer=document.getElementById('controlDrawer');drawer.setAttribute('role','dialog');drawer.setAttribute('aria-modal','true');drawer.setAttribute('aria-label','Control details');drawer.setAttribute('tabindex','-1');drawer.querySelectorAll('button').forEach(b=>{if(!b.textContent.trim())b.setAttribute('aria-label','Close control details');});drawer.focus();};
    document.addEventListener('keydown',event=>{
      if(event.key==='Escape'){closeModal();closeControlDrawer();closeIntegrationWizard();closeOnboarding();return;}
      if(event.key!=='Tab')return;
      const root=document.querySelector('[role="dialog"][aria-modal="true"]');if(!root||!root.getClientRects().length)return;
      const focusable=Array.from(root.querySelectorAll('button:not([disabled]),a[href],input:not([disabled]),select,textarea,[tabindex="0"]')).filter(el=>el.getClientRects().length);
      const first=focusable[0],last=focusable[focusable.length-1];
      if(!first){event.preventDefault();return;}
      if(event.shiftKey&&(document.activeElement===first||document.activeElement===root)){event.preventDefault();last.focus();}
      else if(!event.shiftKey&&(document.activeElement===last||document.activeElement===root)){event.preventDefault();first.focus();}
    });
    window.addEventListener('message',event=>{if(event.source!==window.parent||event.data?.channel!=='compliaid-company-host')return;if(event.data.action==='onboarding')startOnboarding(true);});
'''
marker = "    if (document.readyState === 'loading')"
source = source.replace(marker, bridge + "\n" + marker)
source = source.replace("closeModal(); showToast('Signed out of session (preview mode).', 'info');", "hostAction('signout')")
# Keep example data explicitly separated from real identity and records.
source = source.replace('Switch to LexShield DPCO Portal', 'Open existing DPCO portal')
source = source.replace('<body', '<body data-company-interface="complete"', 1)
source = source.replace('</head>', '''<style>:focus-visible{outline:3px solid #328461;outline-offset:3px}button:disabled{cursor:not-allowed;opacity:.6}@media(prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;transition:none!important}}</style></head>''')
source = source.replace('<meta charset="UTF-8" />', '''<meta charset="UTF-8" />
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline' http: https:; font-src https: data:; img-src data: blob:; connect-src 'none'; form-action 'none'; base-uri 'none'; object-src 'none'; frame-src 'none'" />''')
target=ROOT/'research/design-reference/company.html'
target.parent.mkdir(parents=True,exist_ok=True)
target.write_text(source,encoding='utf-8')
print(f'Built {target} ({len(source)} characters)')
