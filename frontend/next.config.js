// Static site: `npm run build` writes ./out.
// Strict mode is off because it connects a test call twice, which hangs up the agent.
module.exports = { output: "export", reactStrictMode: false };
