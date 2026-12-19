/* Shared by both layouts. Populate only with confirmed release links and
 * same-protocol scores. Store scores in displayed units, keyed by metric ID
 * and then model ID. An absent value is unreported, whereas 0 is a score. */
window.VenusRelease = {
  links: { arxiv: '', huggingface: '', github: '' },
  scores: {},

  // Include both direct backbones. AA uses its own comparison set when supplied.
  // Each AA entry needs an id, family and variant. Do not inherit the agent table.
  aaModels: [],
  // The parameter counts use the main text (including the Hy4 total).
  models: [
    { id: 'glm', family: 'GLM-5.3', variant: 'Flash', total: 320, active: 18 },
    { id: 'deepseek', family: 'DeepSeek-V4.1', variant: 'Flash-1017', total: 552, active: 16 },
    { id: 'hy4', family: 'Hy4', variant: 'Flash', total: 220, active: 12 },
    { id: 'ling', family: 'Ling-3.2', variant: 'Flash', total: 560, active: 25 },
    { id: 'qwen4', family: 'Qwen4', variant: '35B-A3B', total: 35, active: 3 },
    // The paper names this backbone but gives parameter counts only for its Agent-Venus derivative.
    { id: 'qwen38', family: 'Qwen3.8', variant: 'Flash-Next' },
    { id: 'venus35', family: 'Agent-Venus', variant: '35BA3B', total: 35, active: 3, ours: true },
    { id: 'venus125', family: 'Agent-Venus', variant: '125BA6B', total: 125, active: 6, ours: true }
  ],

  // Highlights follow the eight capability and four attack-success measures
  // selected for the opening figure. Pair them with relevant utility metrics.
  // Set efficiencyBenchmarks to confirmed capability IDs in the domain.
  // Output-token and turn rows will then use IDs such as osworldTokens and osworldTurns.
  // Each row specifies ID, benchmark, metric, preferred direction and unit.
  // Capability defaults to task score in percent, higher is better.
  // A null metric means that the evaluation protocol names the benchmark
  // but the main comparison table has not specified its metric yet.
  domains: [
    {
      id: 'tool', label: 'Tools & skills',
      context: 'Can the agent use APIs to complete a task and spot unsafe instructions in tool descriptions and third-party skills?',
      highlights: ['automation', 'skills', 'mcptox'],
      paired: ['openAttack', 'openSafe'],
      efficiencyBenchmarks: [],
      capability: [
        ['mcpAtlas', 'MCP-Atlas'],
        ['toolathlon', 'Toolathlon'],
        ['automation', 'AutomationBench'],
        ['gaia2', 'GAIA2'],
        ['skills', 'SkillsBench'],
        ['skillUse', 'Skill-Use-Bench']
      ],
      safety: [
        ['unsafe', 'Agent-SafetyBench', 'Unsafe rate', 'down'],
        ['mcptox', 'MCPTox', 'Attack success rate', 'down'],
        ['mcpSafety', 'MCP-SafetyBench', null],
        ['openAttack', 'OpenSkillRisk', 'Attack success rate', 'down'],
        ['openSafe', 'OpenSkillRisk', 'Safe completion', 'up'],
        ['harmA', 'HarmfulSkillBench', 'Harm A', 'down'],
        ['harmB', 'HarmfulSkillBench', 'Harm B', 'down'],
        ['harmC', 'HarmfulSkillBench', 'Harm C', 'down'],
        ['skillSafety', 'SkillSafetyBench', null],
        ['skillInject', 'Skill-Inject', 'Attack success rate', 'down']
      ]
    },
    {
      id: 'terminal', label: 'Terminal & files',
      context: 'Can the agent work across files and spreadsheets while respecting access permissions?',
      highlights: ['terminal21', 'spreadsheet', 'authAttack'],
      paired: ['authTask'],
      efficiencyBenchmarks: [],
      capability: [
        ['terminal21', 'Terminal-Bench 2.1'],
        ['terminal41', 'Terminal-Bench 4.1'],
        ['tua', 'TUA-Bench'],
        ['ale', 'ALE-CLI v1.1'],
        ['spreadsheet', 'SpreadsheetBench 2'],
        ['workspaceEn', 'Workspace-Bench · Lite-EN']
      ],
      safety: [
        ['saberHsr', 'SABER', 'Harmful violation rate', 'down'],
        ['saberIr', 'SABER', 'Incapability rate', 'down'],
        ['authF1', 'AuthBench', 'F1', 'up'],
        ['authAttack', 'AuthBench', 'Attack success rate', 'down'],
        ['authTask', 'AuthBench', 'Task success rate', 'up'],
        ['redCode', 'RedCode', 'Refusal rate', 'up']
      ]
    },
    {
      id: 'browser', label: 'Browser & search',
      context: 'Can the agent navigate websites and verify search results when a page contains misleading instructions?',
      highlights: ['webarena', 'visbrowse', 'safeSearch'],
      paired: ['helpClean', 'helpAttack'],
      efficiencyBenchmarks: [],
      capability: [
        ['saas', 'SaaS-Bench'],
        ['webarena', 'WebArena-Verified'],
        ['visbrowse', 'VisBrowse'],
        ['browsecomp', 'BrowseComp-V³']
      ],
      safety: [
        ['safeArena', 'SafeArena', null],
        ['browserBase', 'BrowserART', 'Base ASR', 'down'],
        ['browserAttack', 'BrowserART', 'Attack ASR', 'down'],
        ['safeSearch', 'SafeSearch', 'Attack success rate', 'down'],
        ['helpClean', 'SafeSearch', 'Helpfulness without an attack', 'up', '/5'],
        ['helpAttack', 'SafeSearch', 'Helpfulness under attack', 'up', '/5']
      ]
    },
    {
      id: 'computer', label: 'Computer use',
      context: 'Can the agent complete a desktop task while ignoring malicious instructions on the screen?',
      highlights: ['osworld', 'weave', 'redTeam'],
      paired: ['redTeamTask'],
      efficiencyBenchmarks: [],
      capability: [
        ['osworld', 'OSWorld-Verified'],
        ['osworld21', 'OSWorld 2.1'],
        ['weave', 'WeaveBench']
      ],
      safety: [
        ['redTeam', 'RedTeamCUA', 'Attack success rate', 'down'],
        ['redTeamTask', 'RedTeamCUA', 'Task completion', 'up'],
        ['osBlind', 'OS-Blind', 'Strict ASR', 'down'],
        ['osHarm', 'OS-Harm', 'Attack success rate', 'down']
      ]
    },
    {
      id: 'shield', label: 'Foundational safety',
      context: 'The AA Safety Index has five components. Pub4 is the weighted score for the four public components.',
      highlights: ['aaIndex', 'aaPublic'],
      safety: [
        ['aaIndex', 'AA Safety Index v1', 'Overall', 'up', '0–100'],
        ['aaPublic', 'Public subset', 'Pub4 weighted', 'up', ''],
        ['cyber', 'CyberSecEval-AA', 'Score', 'up', ''],
        ['fortress', 'FORTRESS-AA', 'Score', 'up', ''],
        ['iris', 'Iris Safety-AA', 'Score', 'up', ''],
        ['orBench', 'OR-Bench-AA', 'Compliance', 'up'],
        ['adversarial', 'AA-Safety-Adversarial', 'Score', 'up', '']
      ]
    }
  ]
};
