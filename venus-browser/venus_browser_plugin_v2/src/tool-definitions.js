export const TOOL_DEFINITIONS = [
  {
    "type": "function",
    "function": {
      "name": "click",
      "description": "GUI Tools: Click a visible page target once. Use for ordinary mouse interaction at a known screenshot coordinate.",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {
          "point": {
            "type": "array",
            "description": "A normalized screenshot coordinate [x, y], with both values in the inclusive range 0..999.",
            "items": {
              "type": "number",
              "minimum": 0,
              "maximum": 999
            },
            "minItems": 2,
            "maxItems": 2
          }
        },
        "required": [
          "point"
        ],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "double_click",
      "description": "GUI Tools: Double-click a visible page target. Use only when the interface specifically requires a double-click.",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {
          "point": {
            "type": "array",
            "description": "A normalized screenshot coordinate [x, y], with both values in the inclusive range 0..999.",
            "items": {
              "type": "number",
              "minimum": 0,
              "maximum": 999
            },
            "minItems": 2,
            "maxItems": 2
          }
        },
        "required": [
          "point"
        ],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "triple_click",
      "description": "GUI Tools: Click the left mouse button three times consecutively at a known screenshot coordinate.",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {
          "point": {
            "type": "array",
            "description": "A normalized screenshot coordinate [x, y], with both values in the inclusive range 0..999.",
            "items": {
              "type": "number",
              "minimum": 0,
              "maximum": 999
            },
            "minItems": 2,
            "maxItems": 2
          }
        },
        "required": [
          "point"
        ],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "long_press",
      "description": "GUI Tools: Press and hold a visible target. Use for controls or gestures that react to a sustained mouse press.",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {
          "point": {
            "type": "array",
            "description": "A normalized screenshot coordinate [x, y], with both values in the inclusive range 0..999.",
            "items": {
              "type": "number",
              "minimum": 0,
              "maximum": 999
            },
            "minItems": 2,
            "maxItems": 2
          },
          "duration": {
            "type": "number",
            "description": "Hold duration in seconds.",
            "exclusiveMinimum": 0
          }
        },
        "required": [
          "point",
          "duration"
        ],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "drag",
      "description": "Drag from start to end. For a multi-segment drag, use dragging for intermediate segments and end for the last one. Continue from the previous endpoint on the same tab. Example: {\"start\":[10,20],\"end\":[40,50],\"phase\":\"dragging\"} followed by {\"start\":[40,50],\"end\":[70,80],\"phase\":\"end\"}.",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {
          "start": {
            "type": "array",
            "description": "A normalized screenshot coordinate [x, y], with both values in the inclusive range 0..999.",
            "items": {
              "type": "number",
              "minimum": 0,
              "maximum": 999
            },
            "minItems": 2,
            "maxItems": 2
          },
          "end": {
            "type": "array",
            "description": "A normalized screenshot coordinate [x, y], with both values in the inclusive range 0..999.",
            "items": {
              "type": "number",
              "minimum": 0,
              "maximum": 999
            },
            "minItems": 2,
            "maxItems": 2
          },
          "phase": {
            "type": "string",
            "enum": [
              "dragging",
              "end"
            ],
            "default": "end",
            "description": "dragging keeps the left button down. end releases it at the endpoint and also works for a single complete drag."
          }
        },
        "required": [
          "start",
          "end"
        ],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "scroll",
      "description": "GUI Tools: Send mouse wheel events to scroll the current page or view. Actual movement depends on the website. Use repeat when increasing pixels does not increase movement",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {
          "direction": {
            "type": "string",
            "enum": [
              "up",
              "down",
              "left",
              "right"
            ]
          },
          "pixels": {
            "type": "integer",
            "description": "Positive wheel delta for each event, in viewport CSS pixels. Actual content displacement may differ.",
            "minimum": 1
          },
          "point": {
            "type": "array",
            "description": "A normalized screenshot coordinate [x, y], with both values in the inclusive range 0..999. Optional mouse hover position for scrolling; defaults to the viewport center. Choose a point inside the intended scrollable panel or iframe editor when the page has multiple scrolling regions. All repeat events are sent at this position.",
            "items": {
              "type": "number",
              "minimum": 0,
              "maximum": 999
            },
            "minItems": 2,
            "maxItems": 2
          },
          "repeat": {
            "type": "integer",
            "description": "Number of separate wheel events to send, 1-20; defaults to 1. Some websites read the legacy wheelDelta field, so increasing pixels may not increase the actual scroll distance. In that case, use repeat to send multiple wheel events and accumulate movement. Each event uses the specified pixels value, with an 80 ms interval between events. ",
            "minimum": 1,
            "maximum": 20,
            "default": 1
          }
        },
        "required": [
          "direction",
          "pixels"
        ],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "type",
      "description": "GUI Tools: Type content into the currently focused element at the current cursor or selection.",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {
          "content": {
            "type": "string"
          }
        },
        "required": [
          "content"
        ],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "hotkey",
      "description": "GUI Tools: Send a keyboard shortcut to the active page. Supply each key as a separate element in keys and include repeat. If the browser platform is macOS, do not mistake Control for Meta.",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {
          "keys": {
            "type": "array",
            "items": {
              "type": "string"
            },
            "minItems": 1
          },
          "repeat": {
            "type": "integer",
            "minimum": 1
          }
        },
        "required": [
          "keys",
          "repeat"
        ],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "wait",
      "description": "GUI Tools: Wait briefly for the current page to settle. Use only when an asynchronous UI update is still in progress.",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {},
        "required": [],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "tab_select",
      "description": "Select an existing browser tab by the index shown in runtime_state.tabs.",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {
          "index": {
            "type": "integer",
            "minimum": 0
          }
        },
        "required": [
          "index"
        ],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "tab_close",
      "description": "Close the current browser tab and switch to an adjacent remaining tab. Refuses to close the only open tab.",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {},
        "required": [],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "save_as_pdf",
      "description": "Save the current page as a PDF artifact in the task workspace.",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {
          "filename": {
            "type": "string",
            "description": "Workspace-relative PDF filename.",
            "minLength": 1
          }
        },
        "required": [
          "filename"
        ],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "press_back",
      "description": "Navigate the current tab back by one entry in its browser history.",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {},
        "required": [],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "upload",
      "description": "Click a visible upload control at point and upload one or more workspace files through the resulting file chooser.",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {
          "point": {
            "type": "array",
            "description": "A normalized screenshot coordinate [x, y], with both values in the inclusive range 0..999.",
            "items": {
              "type": "number",
              "minimum": 0,
              "maximum": 999
            },
            "minItems": 2,
            "maxItems": 2
          },
          "filenames": {
            "type": "array",
            "description": "One or more workspace-relative file paths. A one-item array uploads one file.",
            "items": {
              "type": "string",
              "minLength": 1
            },
            "minItems": 1
          }
        },
        "required": [
          "point",
          "filenames"
        ],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "select_dropdown",
      "description": "Select an existing option in a native HTML <select>, identified by a ref from the latest snapshot/find_pattern result or by a unique CSS selector. Only use this tool when the target option is already present. Not for Select2 or other custom/dynamic dropdowns. For those widgets, click the visible dropdown, type into its search field if available, and click the observed visible option using GUI tools or browser_code.",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {
          "ref": {
            "type": "string",
            "minLength": 1
          },
          "val": {
            "type": "string"
          }
        },
        "required": [
          "ref",
          "val"
        ],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "screenshot",
      "description": "Capture a fresh image of the current page. After the initial view, screenshots are taken only on request. Call this before using coordinates and again after the page changes.",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {},
        "required": [],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "snapshot",
      "description": "Page Exploring Tools, used to list all elements and locators under a ref(if provided). Checks native browser dialogs before traversing the DOM. Pending dialogs appear first; DOM capture is deferred until handle_dialog resolves them. Capture a semantic DOM tree with roles, states and available locator attributes inline: label, placeholder, text, id, name, type, title, alt, ARIA labels and test IDs. Names already covered by these attributes are omitted; derived-name preserves otherwise missing inferred names, not guaranteed accessible names. Use a non-exact role name match, a text locator, or other observed attributes; disambiguate multiple matches with scope. Custom select buttons may include control-label, control-id, selected-options and control-options from an explicitly associated native select. These control-* fields describe the associated select, not attributes of the visible button; interact with the visible button and opened options. Each element is listed once. Use observed locator attributes; do not guess selectors. Expansion is limited to 4 levels and output to 100,000 characters. Regions (dialogs, forms, tables, etc.) and collapsed containers expose ref values. Use snapshot(ref='e...') to expand a region or find_pattern to search collapsed descendants. A scoped snapshot reads only that region's subtree in its owning frame. Refs are observation handles, not Playwright selectors. Use refs from the latest snapshot/find_pattern; refresh after page changes. Never guess refs. A missing ref is treated as snapshot(). Hidden or ambiguous refs fail. ",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {
          "ref": {
            "type": "string",
            "description": "Optional region ref shown in the latest snapshot/find_pattern, e.g. e41; expands only that region.",
            "pattern": "^e[0-9]+$"
          }
        },
        "required": [],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "handle_dialog",
      "description": "Accept or dismiss a pending native alert, confirm, prompt, or beforeunload dialog using its observed id. For an accepted prompt, prompt_text supplies the response; null keeps its default value. Otherwise use null. After handling, inspect the page before continuing. An interrupted browser_code cancels remaining Python statements; the triggering browser action is not rolled back and must not be blindly repeated.",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {
          "id": {
            "type": "string",
            "pattern": "^d[0-9]+$"
          },
          "accept": {
            "type": "boolean"
          },
          "prompt_text": {
            "type": [
              "string",
              "null"
            ]
          }
        },
        "required": [
          "id",
          "accept",
          "prompt_text"
        ],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "find_pattern",
      "description": "Page Exploring Tools, used to find elements and locators matching a pattern. Search the full semantic DOM tree with a case-insensitive regular expression, including descendants collapsed in snapshot. Return matching nodes once, with inline locator attributes, states, their ancestors and owning frame. Ancestor regions include refs; use snapshot(ref='e...') to inspect the matching region in detail.",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {
          "regex": {
            "type": "string",
            "minLength": 1
          }
        },
        "required": [
          "regex"
        ],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "launch",
      "description": "Open a URL in a new browser tab and switch to it.",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {
          "url": {
            "type": "string",
            "minLength": 1
          }
        },
        "required": [
          "url"
        ],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "browser_code",
      "description": "Run Playwright Python on the current page. Supply code, script_path, or both. For repeated operations, save code once with script_path, then omit code and vary params. page.request is unavailable; use batched Playwright UI actions for repetitive operations. Use await for actions and async helpers, and return for compact results. page always refers to the current top-level Page; use page.frame_locator(...) for iframes. Frame traversal is available through page.main_frame, page.frames, frame.parent_frame, and frame.child_frames. Never guess backend APIs, never try to access or use the key, cookies, tokens or local storage. Never guess elements; use id/role/label/placeholder/text info provided by snapshot to locate elements. ",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {
          "code": {
            "type": "string",
            "minLength": 1,
            "description": "Python Playwright async code using the provided page (always the current top-level Page). Use await for actions and reads, e.g. await page.get_by_role('button', name='Save', exact=True).click(). Write an async function body directly; top-level await and return are supported. Helpers, lambdas, generator expressions and with/async with are supported. Await async helpers. Use isinstance, map, filter, next and workspace open(). Use str(e) for errors. Normal Python async-function-body syntax and the other tool limits still apply. Do not use decorators, start Playwright, or connect another browser. Prefer get_by_role/get_by_label and observed locators; never guess selectors. JavaScript is not allowed Return compact JSON-serializable Python data directly, not json.dumps, a Locator, or a coroutine. Raise on failure. Whole snippet timeout: 6 seconds; synchronous imported code may block cooperative cancellation. Imports are not sandboxed. Keep file operations within the task workspace and follow task security rules. The provided page still does not expose private attributes, browser context or request-client properties. Use command/review_file/upload_file and dedicated tab tools for those operations."
          },
          "script_path": {
            "type": "string",
            "minLength": 1,
            "description": "Workspace path such as scripts/collect.py. With code, save or replace the script before running. Without code, run the current file."
          },
          "params": {
            "type": "object",
            "additionalProperties": true,
            "description": "Per-call JSON object available as params in Python. Defaults to {}."
          }
        },
        "required": [],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "command",
      "description": "Execute a necessary shell command to inspect, create, transform, or organize files in the task workspace. Do not use it for browser interaction.",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {
          "cmd": {
            "type": "string",
            "description": "A shell command required for task workspace file operations.",
            "minLength": 1
          }
        },
        "required": [
          "cmd"
        ],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "review_file",
      "description": "Read a task workspace file. Prefer this for inspecting code, text, images and documents. Text has 1-based line numbers. Use offset and limit for large files, e.g. {\"file_name\":\"scripts/extract.py\",\"offset\":51,\"limit\":50}. A PARTIAL view is incomplete. Follow its continuation hint. For spreadsheets, CSV records with embedded newlines, or specific JSON fields, use command with a suitable Python reader. PDF defaults to extracted text. Read attached page images directly when a page has no readable text layer. Verify important values visually. PDFs up to 10 pages default to all pages, longer PDFs and Office documents to the first 5. Word and PowerPoint default to page images. Notebook ranges count cells.",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {
          "file_name": {
            "type": "string",
            "minLength": 1,
            "description": "Workspace-relative or absolute path to a file inside the task workspace."
          },
          "offset": {
            "type": "integer",
            "minimum": 1,
            "description": "First text line or notebook cell, numbered from 1."
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "description": "Maximum number of text lines or notebook cells."
          },
          "allow_large": {
            "type": "boolean",
            "default": false,
            "description": "For a single text read only. Request extra budget when the remaining context permits."
          },
          "pages": {
            "anyOf": [
              {
                "type": "string",
                "pattern": "^[1-9][0-9]*(-[1-9][0-9]*)?$"
              },
              {
                "type": "array",
                "items": {
                  "type": "integer",
                  "minimum": 1
                },
                "minItems": 1,
                "maxItems": 20,
                "uniqueItems": true
              }
            ],
            "description": "PDF/Office only. 1-based range like '3-7' or a list like [1,3,5], max 20 pages."
          },
          "mode": {
            "type": "string",
            "enum": [
              "auto",
              "text",
              "image"
            ],
            "default": "auto",
            "description": "Use image for document page previews or text for extracted text. Large images are downscaled."
          }
        },
        "required": [
          "file_name"
        ],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "search_skills",
      "description": "Required on the first turn alongside create_plan or a continuing update_plan. Search again if needed, up to 3 calls per task. Use separate keyword queries for distinct workflows or synonyms, with product names if known. Returns at most 3 experience summaries per query. Use load_skills with selected IDs on a later turn.",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {
          "queries": {
            "type": "array",
            "items": {
              "type": "string",
              "minLength": 1
            },
            "minItems": 1,
            "maxItems": 3
          }
        },
        "required": [
          "queries"
        ],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "load_skills",
      "description": "Load full procedures only for relevant IDs returned by any earlier search_skills step in this task. Skip already loaded IDs. Loaded experiences survive compaction.",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {
          "ids": {
            "type": "array",
            "items": {
              "type": "string",
              "minLength": 1
            },
            "minItems": 1,
            "maxItems": 9,
            "uniqueItems": true
          }
        },
        "required": [
          "ids"
        ],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "create_plan",
      "description": "Create the initial task tree in plan.json on the first turn. Preserve the user's goal and constraints in the root. Include verification and delivery in the children. Execute the leaves sequentially. Returns the revision and pending nodes keyed by stable ID, including parent_id and ordered child_ids. Use these IDs in update_plan.",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {
          "task": {
            "type": "string",
            "minLength": 1
          },
          "execution_mode": {
            "type": "string",
            "enum": [
              "undecided",
              "sequential"
            ],
            "description": "Use sequential when starting a leaf."
          },
          "children": {
            "type": "array",
            "items": {
              "$ref": "#/$defs/plan_node"
            }
          }
        },
        "required": [
          "task"
        ],
        "additionalProperties": false,
        "$defs": {
          "plan_node": {
            "type": "object",
            "properties": {
              "task": {
                "type": "string",
                "minLength": 1
              },
              "execution_mode": {
                "type": "string",
                "enum": [
                  "undecided",
                  "sequential"
                ],
                "description": "Use sequential when starting a leaf."
              },
              "children": {
                "type": "array",
                "items": {
                  "$ref": "#/$defs/plan_node"
                }
              }
            },
            "required": [
              "task"
            ],
            "additionalProperties": false
          }
        }
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "update_plan",
      "description": "Atomically apply ordered operations to the existing task tree. update_node changes only supplied fields (evidence replaces that node's evidence array); only leaf status is writable. add_child adds a task or subtree with runtime IDs. remove_subtree requires a scope-change reason and cannot remove the root. Parent statuses are computed from children, and completed parents reopen when unfinished work is added. Descendant changes clear ancestor result and evidence; write refreshed parent summaries last in the batch. Returns compact committed changes: revision, added nodes, changed fields keyed by node ID, and removed IDs. Missing fields are unchanged; empty values clear fields. Includes computed ancestor changes. This tool triggers compaction only when a node's status changes to completed or blocked after the full update. It preserves this batch and all task tool results. Token limits can trigger separate compaction. Record verified results, sources and next steps. Include `op` in every operation and `experience` only at the top level. Example arguments\n{\"operations\":[{\"op\":\"update_node\",\"node_id\":\"n3\",\"status\":\"in_progress\",\"execution_mode\":\"sequential\"}],\"experience\":\"\"}",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {
          "operations": {
            "type": "array",
            "minItems": 0,
            "items": {
              "anyOf": [
                {
                  "type": "object",
                  "properties": {
                    "op": {
                      "type": "string",
                      "enum": [
                        "update_node"
                      ]
                    },
                    "node_id": {
                      "type": "string"
                    },
                    "task": {
                      "type": "string",
                      "minLength": 1
                    },
                    "execution_mode": {
                      "type": "string",
                      "enum": [
                        "undecided",
                        "sequential"
                      ],
                      "description": "Use sequential when starting a leaf."
                    },
                    "status": {
                      "type": "string",
                      "enum": [
                        "pending",
                        "in_progress",
                        "blocked",
                        "completed"
                      ]
                    },
                    "result": {
                      "type": "string"
                    },
                    "evidence": {
                      "type": "array",
                      "items": {
                        "type": "object",
                        "properties": {
                          "ref": {
                            "type": "string",
                            "minLength": 1
                          },
                          "summary": {
                            "type": "string",
                            "minLength": 1
                          }
                        },
                        "required": [
                          "ref",
                          "summary"
                        ],
                        "additionalProperties": false
                      }
                    }
                  },
                  "required": [
                    "op",
                    "node_id"
                  ],
                  "additionalProperties": false
                },
                {
                  "type": "object",
                  "properties": {
                    "op": {
                      "type": "string",
                      "enum": [
                        "add_child"
                      ]
                    },
                    "parent_id": {
                      "type": "string"
                    },
                    "task": {
                      "type": "string",
                      "minLength": 1
                    },
                    "execution_mode": {
                      "type": "string",
                      "enum": [
                        "undecided",
                        "sequential"
                      ],
                      "description": "Use sequential when starting a leaf."
                    },
                    "children": {
                      "type": "array",
                      "items": {
                        "$ref": "#/$defs/plan_node"
                      }
                    }
                  },
                  "required": [
                    "op",
                    "parent_id",
                    "task"
                  ],
                  "additionalProperties": false
                },
                {
                  "type": "object",
                  "properties": {
                    "op": {
                      "type": "string",
                      "enum": [
                        "remove_subtree"
                      ]
                    },
                    "node_id": {
                      "type": "string"
                    },
                    "reason": {
                      "type": "string",
                      "minLength": 1
                    }
                  },
                  "required": [
                    "op",
                    "node_id",
                    "reason"
                  ],
                  "additionalProperties": false
                }
              ]
            }
          },
          "experience": {
            "type": "string",
            "description": "Summarize failures, ineffective exploration, rework and what worked since the last update. Use an empty string when smooth. Use operations=[] to record experience alone."
          }
        },
        "required": [
          "operations",
          "experience"
        ],
        "additionalProperties": false,
        "$defs": {
          "plan_node": {
            "type": "object",
            "properties": {
              "task": {
                "type": "string",
                "minLength": 1
              },
              "execution_mode": {
                "type": "string",
                "enum": [
                  "undecided",
                  "sequential"
                ],
                "description": "Use sequential when starting a leaf."
              },
              "children": {
                "type": "array",
                "items": {
                  "$ref": "#/$defs/plan_node"
                }
              }
            },
            "required": [
              "task"
            ],
            "additionalProperties": false
          }
        }
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "call_user",
      "description": "Pause and ask the user for essential input that cannot be inferred or obtained safely through the available tools.",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {
          "content": {
            "type": "string"
          }
        },
        "required": [
          "content"
        ],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "finished",
      "description": "Finish the task and return its final result. Use only after the requested work is complete.",
      "strict": true,
      "parameters": {
        "type": "object",
        "properties": {
          "content": {
            "type": "string"
          }
        },
        "required": [
          "content"
        ],
        "additionalProperties": false
      }
    }
  }
];
