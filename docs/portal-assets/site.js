const lessons = {
  runway: ['runway','沿跑道中线依次点选 17 端和 35 端，核对编号。两端的停止道单独设置。','Click the center of the 17 and 35 ends in sequence. Check the numbers and set the stopways separately.'],
  trim: ['segments','右键点「末端截断」选切右端，左键选切左端。检查红色虚线后，左键点画布确认，按 Esc 取消。','Right-click the trim tool to remove the right end or left-click for the left end. Check the red dashes, then left-click the canvas to confirm or press Esc to cancel.'],
  pier: ['terminal','先点航站楼外墙，向机坪挤出指廊。再从指廊外沿起笔，把廊桥伸向机头位置。','Extend the pier from the terminal wall toward the apron. Start the bridge on the pier edge and extend it toward the aircraft nose.'],
  stand: ['stand','把引入线起点吸附到滑行道中线，第二点确定机头停止位置，按回车完成。','Snap the lead-in to the taxiway centerline. Click the nose stop position and press Enter.'],
  chart: ['export','缩放至选区适合图框，检查两端编号、指北针和图例，再用航图模式导出 PNG。','Fit the selection to the frame. Check runway numbers, north arrow and legend before exporting a PNG in chart mode.']
};
const video = document.querySelector('#details video');
const buttons = [...document.querySelectorAll('[data-id]')];
const language = document.querySelector('#language');
const range = document.querySelector('[type=range]');
const search = document.querySelector('[type=search]');
const labels = [...document.querySelectorAll('[data-en]')];
const original = labels.map(el => [...el.childNodes]);
let selected = buttons[0];
let en = false;

function describe() {
  const [page, zhTip, enTip] = lessons[selected.dataset.id];
  document.querySelector('#tip').textContent = en ? enTip : zhTip;
  document.querySelector('#guide').href = 'wiki/' + page + '.html';
  video.setAttribute('aria-label', selected.querySelector('span').textContent);
  for (const button of buttons) button.setAttribute('aria-pressed', String(button === selected));
}
for (const button of buttons) button.onclick = () => {
  if (selected !== button) {
    selected = button;
    const base = 'portal-assets/demo-' + button.dataset.id;
    video.poster = base + '.webp';
    video.src = base + '.mp4';
    describe();
  }
  video.play().catch(() => { /* Native controls remain available. */ });
};
range.oninput = () => range.parentElement.style.setProperty('--split', range.value + '%');
range.oninput();
language.onclick = () => {
  en = !en;
  document.documentElement.lang = en ? 'en' : 'zh-CN';
  document.title = en ? 'Airport Canvas — Aerodrome Editor' : 'Airport Canvas — 机场绘图编辑器';
  language.textContent = en ? '中文' : 'EN';
  labels.forEach((el, i) => el.replaceChildren(...(en ? [el.dataset.en] : original[i])));
  range.setAttribute('aria-label', en ? 'Sketch percentage' : '线稿显示比例');
  search.placeholder = en ? 'Search the Chinese Wiki, e.g. 机位编号' : '试试「转弯半径」或「机位编号」';
  search.setAttribute('aria-label', en ? 'Search Wiki' : '搜索 Wiki');
  describe();
};
describe();
