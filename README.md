## Initial Idea
I won't write such a detailed flow here but this is what i want to do by now (No this text is not for an LLM it's for me to remember what the fk i need to do)

* Input (PDF) 
* OCR (If needed, some times text is already readable)
* Check for the right font to use if the **fontFamilly** is null
* Identify language (for translation purposes)
* Add black boxes on the spots where we had the previous languages (dim of black boxes should be personalized between 0 to 1, eg:  0.6)
* Translate (Source language > Target Language), maybe using an LLM or traditional AI
* Output PDF


## Stuff that might be needed

* By now i will keep it simple and just do a gray/dark box behind the text we are replacing, but i believe we can go a step further and take the color surrounding that text and replace it so it looks fancier.


## LLM Usage?

Maybe we won't need an LLM for such a simple task, maybe some already written ways to do translations is enough, let's take a look further in to this