'use strict';
(() => {
  const get = id => document.getElementById(id);
  const current = () => modelInventory.find(model => model.id === get('modelSelect').value);
  const samplingForm = get('modelSamplingForm');
  const samplingStatus = get('modelSamplingStatus');
  const samplingFields = [...samplingForm.querySelectorAll('input')];
  let saving = false;

  function load() {
    const model = current();
    const options = model?.options || {};
    get('modelProjector').value = options.projector || '';
    get('modelDraft').value = options.draft || '';
    get('modelReasoning').value = options.reasoning || 'auto';
    get('modelThinkingSupport').textContent = model?.thinking_supported
      ? 'Thinking detected in this model’s chat template. Extended turns it on for that reply.'
      : 'Native thinking was not detected in this model’s chat template. Extended can still ask it to check its answer.';
    get('modelArchitecture').textContent = model?.name || '';
    get('modelArchitecture').title = model?.original_name || '';
    get('modelDisplayName').value = model?.name || '';
    get('modelDisplayName').placeholder = model?.original_name || '';
    get('modelDisplayName').title = model?.original_name || '';
    get('modelRenameForm').querySelector('button').disabled = !model || get('modelSelect').disabled;
    get('modelSetupNotice').textContent = '';
    get('saveModelSetup').disabled = saving || !model || get('modelSelect').disabled;
    for (const input of samplingFields) input.value = model?.sampling?.[input.name] ?? '';
    for (const control of samplingForm.querySelectorAll('input,button')) {
      control.disabled = !model || get('modelSelect').disabled;
    }
    samplingStatus.textContent = '';
  }

  async function saveSampling(reset) {
    const model = current();
    if (!model) return;
    const buttons = [...samplingForm.querySelectorAll('button')];
    buttons.forEach(button => button.disabled = true);
    const data = {id:model.id};
    if (!reset) for (const input of samplingFields) {
      if (input.value !== '') data[input.name] = input.valueAsNumber;
    }
    try {
      const saved = await json('/api/models/sampling',{method:'PUT',body:JSON.stringify(data)});
      const index = modelInventory.findIndex(item => item.id === saved.id);
      if (index >= 0) modelInventory[index] = saved;
      if (current()?.id === model.id) {
        for (const input of samplingFields) input.value = saved.sampling?.[input.name] ?? '';
        samplingStatus.textContent = reset ? 'Response defaults restored.' : 'Response controls saved for the next reply.';
      }
    } catch (error) {
      if (current()?.id === model.id) samplingStatus.textContent = error.message;
    } finally {
      buttons.forEach(button => button.disabled = !current() || get('modelSelect').disabled);
    }
  }
  samplingForm.onsubmit = event => {event.preventDefault();saveSampling(false);};
  get('resetModelSampling').onclick = () => saveSampling(true);

  get('modelRenameForm').onsubmit = async event => {
    event.preventDefault();
    const model = current();
    if (!model || event.submitter.disabled) return;
    event.submitter.disabled = true;
    try {
      await json('/api/models/rename', {method:'POST',body:JSON.stringify({id:model.id,name:get('modelDisplayName').value})});
      await loadModels(model.id);
      await pollStatus();
      toast('Model name saved.');
    } catch (error) {
      toast(error.message);
    } finally {
      event.submitter.disabled = !current() || get('modelSelect').disabled;
    }
  };

  for (const [buttonId, inputId] of [['browseProjector', 'modelProjector'], ['browseDraft', 'modelDraft']]) {
    const button = get(buttonId);
    const showBrowse = () => { button.hidden = !window.pywebview?.api?.choose_gguf; };
    window.addEventListener('pywebviewready', showBrowse);
    showBrowse();
    button.onclick = async () => {
      const modelId = current()?.id;
      button.disabled = true;
      try {
        const path = await window.pywebview.api.choose_gguf();
        if (path && current()?.id === modelId) get(inputId).value = path;
      } catch (error) {
        get('modelSetupNotice').textContent = error.message || 'Could not open the file picker.';
      } finally {
        button.disabled = false;
      }
    };
  }

  get('modelSetupForm').onsubmit = async event => {
    event.preventDefault();
    if (saving) return;
    if (state.busy || state.preparing || state.live) {
      toast('Finish the current reply or Live voice before changing model setup.');
      return;
    }
    const model = current();
    if (!model) return;
    const previous = model.options || {};
    const readPath = id => get(id).value.trim().replace(/^"(.+)"$/, '$1');
    const projector = readPath('modelProjector');
    const draft = readPath('modelDraft');
    let speculation = previous.speculation || 'none';
    if (draft !== (previous.draft || '')) speculation = draft ? 'draft-mtp' : 'none';
    saving = true;
    get('saveModelSetup').disabled = true;
    try {
      const saved = await json('/api/models/options', {
        method: 'POST',
        body: JSON.stringify({
          id: model.id,
          family: previous.family || 'auto',
          projector,
          audio: Boolean(projector && projector === previous.projector && previous.audio),
          speculation,
          draft,
          draft_tokens: previous.draft_tokens || 3,
          reasoning: get('modelReasoning').value,
        }),
      });
      const index = modelInventory.findIndex(item => item.id === saved.id);
      if (index >= 0) modelInventory[index] = saved;
      describeModel();
      document.dispatchEvent(new Event('v6-models-loaded'));
      if (current()?.id === model.id) get('modelSetupNotice').textContent = 'Model setup saved.';
      await pollStatus();
    } catch (error) {
      if (current()?.id === model.id) get('modelSetupNotice').textContent = error.message;
    } finally {
      saving = false;
      get('saveModelSetup').disabled = !current() || get('modelSelect').disabled;
    }
  };

  get('modelSelect').addEventListener('change', load);
  document.addEventListener('v6-models-loaded', load);
})();
