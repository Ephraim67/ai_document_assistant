That's the whole system in one glance: a browser talking to one FastAPI process, which leans on three backing services PostgreSQL, object storage (the raw files), and Redis with the arq worker (durable background processing). Both the API and the worker also call out to OpenAI for embeddings and chat completions, which I've left off the diagram to keep it readable think of it as a fourth quiet dependency both the middle and right boxes reach for.

<img width="1011" height="537" alt="image" src="https://github.com/user-attachments/assets/fe437003-cb4e-4c1b-bf03-bdba0266cd90" />

That "Queue job" step is the moment the API hands off and returns immediately the frontend badge shows processing while the worker terminal does the real work in the background, exactly what you saw in your last upload log.

<img width="353" height="726" alt="image" src="https://github.com/user-attachments/assets/19ea0762-63b6-46b6-82d9-1c6b7ba4cf34" />

That "Embed question" step is the subtle one worth calling out: if you're continuing a conversation, it quietly folds in your previous question before embedding so "What about internationally?" actually retrieves the right chunk even though those two words alone wouldn't tell you much. And "Persist + respond" is where both your question and the assistant's answer land in the messages table, which is exactly what lets the next question in that same thread see this one as history

<img width="388" height="681" alt="image" src="https://github.com/user-attachments/assets/acb3d353-7694-4b01-99de-51639e97b40b" />



