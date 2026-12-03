# Portfolio integration decisions

P8 is a companion repository to [Computer-use capability discovery and replay](https://github.com/ThePhysic/interface-ai-computer-use). Its compiled capability is specific to a fictional banking UI. P8 carries forward the split between discovery and recorded replay, typed actions and independent checkpoints.

| Existing project | Inspected boundary | P8 decision |
| --- | --- | --- |
| AI Security Engineering Platform | Job ownership, worker fencing, PostgreSQL migrations and isolated runners | Adopt durable ownership and stable operation identity for tools with external effects. |
| LLM Fine-Tuning & Serving | OpenAI-compatible chat completion endpoint, Hugging Face Qwen snapshot and adapter registry | Reuse the model cache and support the existing serving API. Model training and adapter release stay upstream. |
| Robotics Simulation & Visual SLAM (P4) | RGB-D replay over ROS 2 and time-stamped spatial diagnostics | Use ROS 2 observations as an integration boundary. The reference simulator supplies an interactive environment with independent outcome checks. |
| Multimodal Video Intelligence (P3) | Native inference and structured observations | Keep perception behind a tool contract so alternative implementations can provide comparable observations. |
| Visual Inspection Platform | Asynchronous jobs, revision handling and client status updates | Use task IDs and optimistic revision checks for human review. |
| P1, P2 and P7 | Versioned evaluation records, provenance-aware retrieval and governed data respectively | Integrate through model, tool and artifact interfaces as needed. Each application runs on its own. |
