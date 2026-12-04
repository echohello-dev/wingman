const fetch = globalThis.fetch;

// Node preloads this before test modules and passes the preload to forked fixtures.
globalThis.fetch = async (input, init) => {
  const { hostname } = new URL(input instanceof Request ? input.url : input);
  if (hostname === 'slack.com' || hostname.endsWith('.slack.com')) {
    throw new Error('Slack HTTP calls must be mocked in runtime tests');
  }
  return fetch(input, init);
};
