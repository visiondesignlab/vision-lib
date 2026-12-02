import {cloudAdminSession,cloudAdminLogin,cloudAdminLogout} from './video-library.js';
import {teamVideoManager} from './cms-team-videos.js';
const {path,emptyState}=window.VisionSite;
export function createCMS({navigate,replaceURL,onSessionChange,onContentChange}) {
  const root=document.createElement('div');root.id='cms';root.className='cms-body';
  let active=false,revision=0,stop=null,busy=false;
  const $=selector=>root.querySelector(selector);
  function deactivate(){active=false;++revision;stop?.();stop=null;root.replaceChildren();}
  function login(){
    stop?.();onSessionChange(false);
    root.innerHTML=`<section class="login-main"><div class="head"><h1>内容管理</h1><span class="sub">登录后管理团队习作</span></div><form class="login-form"><h2>进入内容管理平台</h2><p>输入管理密码，继续你的内容工作。</p><label class="field" for="password"><span>管理密码</span></label><div class="password-wrap"><input id="password" type="password" required autocomplete="current-password" placeholder="请输入密码" maxlength="256"><button id="show-password" type="button" aria-label="显示密码">显示</button></div><div class="error" role="alert" id="login-error"></div><button type="submit" class="btn primary">登录工作台</button><a class="login-back" href="${path('/?tab=video')}" data-link>返回内容浏览</a><p class="login-note">可编辑和删除团队上传的视频，修改立即生效。</p></form></section>`;
    $('#show-password').onclick=()=>{const input=$('#password');input.type=input.type==='password'?'text':'password';$('#show-password').textContent=input.type==='password'?'显示':'隐藏';};
    $('.login-form').onsubmit=async e=>{e.preventDefault();if(busy)return;busy=true;const button=$('[type=submit]');button.disabled=true;$('#login-error').textContent='';
      try{await cloudAdminLogin($('#password').value);$('#password').value='';onSessionChange(true);replaceURL(path('/cms/team-videos'));await render();}
      catch(error){$('#login-error').textContent=error.message;}
      finally{busy=false;button.disabled=false;}};
    $('#password').focus();
  }
  async function render(){
    active=true;stop?.();const seq=++revision;
    root.innerHTML=emptyState({icon:'time',title:'正在打开内容工作台',description:'请稍候。',busy:true});
    try{await cloudAdminSession();if(!active||seq!==revision)return;onSessionChange(true);
      root.innerHTML=`<div class="workspace"><header class="cms-subnav"><span class="muted">内容管理</span><nav aria-label="CMS 二级导航"><a class="chip on" aria-current="page" href="${path('/cms/team-videos')}" data-link>团队习作</a></nav><button class="btn small" id="cms-logout">退出登录</button></header><div class="main" id="main"></div></div>`;
      $('#cms-logout').onclick=async()=>{try{await cloudAdminLogout();login();}catch(error){const toast=document.querySelector('#toast');toast.textContent=error.message;toast.hidden=false;}};
      stop=teamVideoManager($('#main'),{onChange:onContentChange,onUnauthorized:login});
    }catch(error){if(!active||seq!==revision)return;if(error.status===401)return login();
      root.innerHTML=emptyState({icon:'folder',title:'工作台暂时无法加载',description:'请检查网络连接后重试。',actionsHTML:'<button class="btn" data-retry>重新加载</button>'});$('[data-retry]').onclick=render;}
  }
  return{element:root,render,deactivate,canLeave:()=>!busy,prepareNavigation:()=>{},refreshCounts:()=>{}};
}
