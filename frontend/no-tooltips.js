// No hover hints anywhere in the studio (user, 3 December 2026: «при кожному наведенні появлятися нічого немає. Це лише
// просто лишнє»). The browser shows an element's `title` as a hint: every title is taken off as soon as it appears and
// kept as the element's aria-label, so screen readers still name the button. A place that should keep its hint gets
// data-keep-title.
(()=>{
  const strip=element=>{
    if(element.nodeType!==1||!element.hasAttribute('title')||element.hasAttribute('data-keep-title'))return;
    const text=element.getAttribute('title');
    if(text&&!element.hasAttribute('aria-label')&&!element.textContent.trim())element.setAttribute('aria-label',text);
    element.removeAttribute('title');
  };
  const sweep=root=>{strip(root);if(root.querySelectorAll)for(const element of root.querySelectorAll('[title]'))strip(element);};
  new MutationObserver(records=>{
    for(const record of records){
      if(record.type==='attributes')strip(record.target);
      else for(const node of record.addedNodes)if(node.nodeType===1)sweep(node);
    }
  }).observe(document.documentElement,{subtree:true,childList:true,attributes:true,attributeFilter:['title']});
  sweep(document.documentElement);
})();
