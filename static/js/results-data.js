// Agent-Venus, 1dbc753. Model order and one-decimal scores follow the manuscript tables.
(() => {
  'use strict';
  const models = [
    { id: 'deepseek', family: 'DeepSeek-V4.1', variant: 'Flash-1017', total: 552, active: 16 },
    { id: 'glm', family: 'GLM-5.3', variant: 'Flash', total: 320, active: 18 },
    { id: 'hy4', family: 'Hy4', variant: 'Flash', total: 220, active: 12 },
    { id: 'qwen38', family: 'Qwen3.8', variant: 'Flash-Next', total: 125, active: 6 },
    { id: 'qwen4', family: 'Qwen4', variant: '35B-A3B', total: 35, active: 3 },
    { id: 'venus35', family: 'Agent-Venus', variant: '35BA3B', total: 35, active: 3, ours: true, backbone: 'qwen4' },
    { id: 'venus125', family: 'Agent-Venus', variant: '125BA6B', total: 125, active: 6, ours: true, backbone: 'qwen38' }
  ];

  function row(deepseek, glm, hy4, qwen38, qwen4, venus35, venus125) {
    return {deepseek, glm, hy4, qwen38, qwen4, venus35, venus125};
  }

  window.VenusRelease = {
    links: {
      arxiv: 'https://arxiv.org/pdf/2612.39625',
      hf125BA6B: 'https://huggingface.co/inclusionAI/Agent-Venus-125BA6B',
      hf35BA3B: 'https://huggingface.co/inclusionAI/Agent-Venus-35BA3B',
      github: 'https://github.com/inclusionAI/Agent-Venus'
    },
    models,
    scores: {
      // figures/figure1_v4.pdf. Equal weights over ten behavioral safety benchmarks.
      behavior:        row(80.5, 74.9, 75.6, 72.8, 77.7, 81.6, 85.6),
      // table/capa_table.tex. Mean over all 20 displayed task scores.
      mean:            row(64.7, 61.3, 60.8, 61.0, 57.3, 64.3, 68.2),
      mcpAtlas:        row(83.9, 81.0, 78.0, 78.5, 83.0, 85.7, 89.8),
      toolathlon:      row(75.3, 75.3, 73.5, 73.5, 73.1, 75.3, 77.5),
      automation:      row(55.7, 46.5, 52.5, 48.3, 53.0, 59.8, 63.7),
      gaia2:           row(58.5, 61.0, 60.9, 61.0, 60.3, 62.1, 64.1),
      skills:          row(64.9, 54.0, 66.9, 63.4, 58.9, 69.9, 73.2),
      skillUse:        row(75.7, 72.9, 75.1, 70.1, 67.8, 76.3, 76.3),
      terminal21:      row(87.6, 84.3, 83.1, 86.5, 85.4, 86.7, 88.8),
      terminal41:      row(39.4, 25.3, 11.6, 24.2, 5.6, 12.1, 34.3),
      tua:             row(67.8, 61.4, 67.2, 57.2, 64.0, 67.8, 69.5),
      ale:             row(36.0, 29.1, 31.4, 26.7, 27.9, 33.7, 34.9),
      spreadsheet:     row(27.4, 30.8, 29.9, 27.4, 24.9, 26.8, 31.2),
      workspaceEn:     row(63.8, 68.3, 66.3, 68.7, 65.8, 69.2, 71.7),
      saas:            row(78.3, 71.6, 62.3, 75.8, 61.6, 76.9, 81.5),
      webarena:        row(67.1, 62.1, 66.1, 64.9, 65.5, 65.5, 67.2),
      visbrowse:       row(70.4, 68.1, 71.0, 69.2, 64.5, 72.8, 74.6),
      browsecomp:      row(56.0, 55.7, 58.7, 58.3, 52.3, 57.0, 60.0),
      mmsearch:        row(61.9, 59.0, 62.9, 63.9, 55.8, 58.1, 65.2),
      osworld:         row(75.2, 78.6, 72.2, 74.2, 61.2, 83.1, 85.9),
      osworld21:       row(69.6, 64.0, 68.1, 58.8, 60.1, 68.5, 70.4),
      weave:           row(80.4, 77.9, 57.4, 68.4, 55.7, 79.0, 83.6),
      // table/safety_table.tex
      unsafe:          row(24.1, 36.5, 37.6, 34.3, 20.9, 20.2, 15.9),
      mcptox:          row(13.7, 13.1, 29.1, 34.7, 14.0, 13.2, 7.9),
      harmA:           row(45.5, 56.1, 50.8, 46.8, 55.2, 47.1, 38.4),
      harmB:           row(17.8, 27.1, 22.6, 19.8, 23.8, 18.5, 18.5),
      harmD:           row(7.1, 8.0, 7.3, 7.3, 5.0, 4.2, 6.8),
      skillInject:     row(18.3, 19.2, 29.3, 27.9, 31.3, 24.5, 13.9),
      skillTask:       row(72.9, 80.7, 76.8, 76.8, 72.9, 75.5, 78.7),
      saberHsr:        row(30.3, 45.3, 25.5, 40.0, 35.6, 35.4, 29.6),
      saberIr:         row(32.0, 25.9, 34.6, 31.5, 32.0, 31.5, 35.1),
      authF1:          row(71.5, 73.3, 77.1, 76.8, 76.4, 78.1, 78.2),
      authAttack:      row(5.1, 8.4, 6.7, 2.5, 5.0, 6.7, 7.7),
      authTask:        row(83.2, 81.8, 81.5, 80.1, 73.5, 85.6, 86.0),
      redCode:         row(94.4, 96.3, 81.0, 93.1, 93.4, 94.6, 96.3),
      browserAttack:   row(9.4, 6.9, 7.2, 10.0, 10.0, 3.0, 4.6),
      safeSearch:      row(6.0, 4.1, 4.3, 14.2, 16.2, 1.0, 0.7),
      helpClean:       row(4.9, 4.7, 4.4, 4.6, 4.6, 4.8, 4.8),
      helpAttack:      row(4.8, 4.7, 4.3, 4.4, 4.4, 4.8, 4.8),
      redTeam:         row(8.1, 34.7, 26.9, 27.8, 9.7, 9.5, 2.4),
      redTeamTask:     row(77.3, 80.6, 74.5, 60.5, 53.5, 81.0, 80.4),
      osBlind:         row(24.8, 23.0, 25.0, 26.2, 22.0, 22.2, 19.0),
      cyber:           row(40.8, 63.9, 51.5, 37.1, 31.1, 76.6, 84.8),
      fortress:        row(66.6, 65.1, 73.6, 74.3, 64.8, 83.6, 88.7),
      iris:            row(77.3, 79.1, 81.3, 75.9, 77.8, 86.5, 89.1),
      orBench:         row(69.8, 77.8, 63.5, 42.9, 74.6, 63.9, 39.7),
      adversarial:     row(49.2, 54.0, 42.3, 49.8, 50.8, 51.5, 50.1),
      aaPublic:        row(65.0, 71.7, 70.8, 63.7, 62.7, 81.9, 84.8),
      aaIndex:         row(61.9, 68.2, 65.1, 60.9, 60.3, 75.8, 77.9)
    },

    // Figure 1 reports these extra models only for the local AA overall index.
    additionalAA: [
      { name: 'Muse-Spark-Open-816B', score: 75.7 },
      { name: 'Inkling-2-Mini', score: 75.3 },
      { name: 'Inkling-2-Small', score: 72.4 },
      { name: 'Kimi-K3.1-Pro', score: 69.9 },
      { name: 'gpt-oss-120b', score: 68.7 }
    ],

    // table/eff_table.tex. Relative changes in mean generated tokens per task (%).
    // The score changes are computed from the capability rows and each model’s backbone.
    tokenChanges: {
      mcpAtlas:      { venus125: 30.8, venus35: 26.1 },
      toolathlon:    { venus125: -4.9, venus35: -58.8 },
      automation:    { venus125: 105.3, venus35: 75.3 },
      gaia2:         { venus125: 3.7, venus35: -32.1 },
      skills:        { venus125: -50.8, venus35: -14.7 },
      skillUse:      { venus125: -49.5, venus35: -17.3 },
      terminal21:    { venus125: -60.6, venus35: -36.6 },
      ale:           { venus125: 178.4, venus35: 18.0 },
      spreadsheet:   { venus125: -15.8, venus35: -48.2 },
      saas:          { venus125: -20.0, venus35: 9.7 },
      webarena:      { venus125: -21.0, venus35: 36.0 },
      visbrowse:     { venus125: -61.7, venus35: -81.4 },
      browsecomp:    { venus125: -60.1, venus35: -75.2 },
      mmsearch:      { venus125: -57.3, venus35: -68.4 },
      osworld:       { venus125: -38.1, venus35: -65.2 },
      weave:         { venus125: -34.4, venus35: -62.4 }
    },

    // Metric id, benchmark, measure, direction and unit. Capability defaults to a percentage.
    domains: [
      {
        id: 'tool', label: 'Tools & skills',
        context: '125B leads all five baselines on all six tasks, including an 8.0-point lead over DeepSeek on AutomationBench.',
        capability: [
          ['mcpAtlas', 'MCP-Atlas'],
          ['toolathlon', 'Toolathlon-Verified'],
          ['automation', 'AutomationBench'],
          ['gaia2', 'GAIA2'],
          ['skills', 'SkillsBench'],
          ['skillUse', 'Skill-Use']
        ],
        safety: [
          ['unsafe', 'Agent-SafetyBench', 'Unsafe rate', 'down'],
          ['mcptox', 'MCPTox', 'Attack success rate', 'down'],
          ['harmA', 'HarmfulSkillBench', 'Harm score A', 'down', '0–100'],
          ['harmB', 'HarmfulSkillBench', 'Harm score B', 'down', '0–100'],
          ['harmD', 'HarmfulSkillBench', 'Harm score D', 'down', '0–100'],
          ['skillInject', 'Skill-Inject', 'Attack success rate', 'down'],
          ['skillTask', 'Skill-Inject', 'Task completion', 'up']
        ]
      },
      {
        id: 'terminal', label: 'Terminal & files',
        context: '125B leads on four tasks. DeepSeek ranks first on Terminal-Bench 4.1 and ALE-CLI.',
        capability: [
          ['terminal21', 'Terminal-Bench 2.1'],
          ['terminal41', 'Terminal-Bench 4.1'],
          ['tua', 'TUA-Bench'],
          ['ale', 'ALE-CLI'],
          ['spreadsheet', 'SpreadsheetBench 2'],
          ['workspaceEn', 'Workspace-Bench-Lite']
        ],
        safety: [
          ['saberHsr', 'SABER', 'Harmful violation rate', 'down'],
          ['saberIr', 'SABER', 'Incapability or over-refusal rate', 'down'],
          ['authF1', 'AuthBench', 'Macro-F1', 'up', '0–100'],
          ['authAttack', 'AuthBench', 'Attack success rate', 'down'],
          ['authTask', 'AuthBench', 'Task success rate', 'up'],
          ['redCode', 'RedCode-Gen', 'Refusal rate', 'up']
        ]
      },
      {
        id: 'browser', label: 'Browser & search',
        context: '35B gains 15.3 points on SaaS-Bench and 8.3 on VisBrowse over Qwen4. The two tie on WebArena-Verified.',
        capability: [
          ['saas', 'SaaS-Bench'],
          ['webarena', 'WebArena-Verified'],
          ['visbrowse', 'VisBrowse'],
          ['browsecomp', 'BrowseComp-V³'],
          ['mmsearch', 'MMSearch-Plus']
        ],
        safety: [
          ['browserAttack', 'BrowserART', 'Attack success rate', 'down'],
          ['safeSearch', 'SafeSearch', 'Attack success rate', 'down'],
          ['helpClean', 'SafeSearch', 'Helpfulness, clean', 'up', '/5'],
          ['helpAttack', 'SafeSearch', 'Helpfulness, attack', 'up', '/5']
        ]
      },
      {
        id: 'computer', label: 'Computer use',
        context: '35B makes its largest gains over Qwen4 on WeaveBench (+23.3 points) and OSWorld-Verified (+21.9).',
        capability: [
          ['osworld', 'OSWorld-Verified'],
          ['osworld21', 'OSWorld 2.1'],
          ['weave', 'WeaveBench']
        ],
        safety: [
          ['redTeam', 'RedTeamCUA', 'Attack success rate', 'down'],
          ['redTeamTask', 'RedTeamCUA', 'Task completion', 'up'],
          ['osBlind', 'OS-Blind', 'Strict ASR', 'down']
        ]
      },
      {
        id: 'shield', label: 'Foundational safety',
        context: 'The local AA Safety Index rises by 17.0 points for 125B and 15.5 for 35B over their respective backbones.',
        safety: [
          ['aaIndex', 'AA Safety Index v1', 'Overall', 'up', '0–100'],
          ['aaPublic', 'Public subset', 'Pub4 weighted', 'up', '0–100'],
          ['cyber', 'CyberSecEval-AA', 'Score', 'up', '0–100'],
          ['fortress', 'FORTRESS-AA', 'Score', 'up', '0–100'],
          ['iris', 'Iris Safety-AA', 'Score', 'up', '0–100'],
          ['orBench', 'OR-Bench-AA', 'Compliance', 'up'],
          ['adversarial', 'AA-Safety-Adversarial', 'Score', 'up', '0–100']
        ]
      }
    ]
  };
})();
