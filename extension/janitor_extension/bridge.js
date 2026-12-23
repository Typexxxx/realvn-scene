'use strict';

globalThis.smBridge = {
  create(request, publish = () => {}) {
    let timer, watch = 0, ticket = 0, state, dependencyIssue;

    async function read(path) {
      let response;
      try {
        response = await request({kind: 'bridge', method: 'GET', path, timeout: 10000});
      } catch {
        return {issue: 'no response'};
      }
      if (response.status !== 200) return {status: response.status, issue: 'HTTP ' + response.status};
      try {
        const data = JSON.parse(response.text);
        if (data && typeof data === 'object' && !Array.isArray(data)) return {status: 200, data};
      } catch {
        // Report a malformed response alongside connection status.
      }
      return {status: 200, issue: 'invalid response'};
    }

    async function refresh(probe = true) {
      const sequence = ++ticket;
      const [last, setup] = await Promise.all([
        read('/v1/scene/last?hub=1'),
        probe ? read('/v1/scene/setup') : null,
      ]);
      const dependencies = setup ? setup.data : state?.dependencies;
      const setupIssue = setup ? setup.issue : dependencyIssue;
      const wrongKey = last.status === 401 || setup?.status === 401;
      const up = Boolean(last.data || setup?.data);
      const malformed = last.status === 200 || setup?.status === 200;
      const httpStatus = last.status || setup?.status;
      const result = {
        checkedAt: Date.now(),
        status: wrongKey ? 'Bridge reached · check key' : up ? 'Up'
          : malformed ? 'Invalid bridge response' : httpStatus ? 'HTTP ' + httpStatus : 'Down',
        up: wrongKey || up,
        details: [
          last.issue && 'Scene status: ' + last.issue,
          setupIssue && 'Dependency check: ' + setupIssue,
        ].filter(Boolean).join(' · '),
        waiting: Number.isInteger(last.data?.queue?.waiting) ? last.data.queue.waiting : null,
        activeStep: last.data?.queue?.activeStep || '',
        recent: Array.isArray(last.data?.recent) ? last.data.recent : null,
        dependencies: dependencies ? {comfyui: dependencies.comfyui, ollama: dependencies.ollama} : null,
      };
      if (sequence !== ticket) return;
      dependencyIssue = setupIssue;
      state = result;
      publish(result);
      return result;
    }

    const stop = () => { watch++; ticket++; clearTimeout(timer); };
    return {
      refresh,
      stop,
      start() {
        stop();
        const generation = watch;
        const tick = async (probe) => {
          await refresh(probe);
          if (watch === generation) timer = setTimeout(() => tick(false), 2500);
        };
        tick(true);
      },
    };
  },
};
