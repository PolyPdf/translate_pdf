## Translate PDF

Translate PDF is a simple tool designed to translate PDF documents into your preferred language. It combines OCR
(Optical Character Recognition) and translation technologies to extract and translate text from both scanned and digital
PDFs.

## Requirements

* [tesseract](https://github.com/tesseract-ocr/tesseract)
* [uv](https://docs.astral.sh/uv/)

## Initial Idea

I won't write such a detailed flow here but this is what i want to do by now (No this text is not for an LLM it's for me
to remember what the fk i need to do)

* Input (PDF)
* OCR (If needed, some times text is already readable)
~~* Check for the right font to use if the **fontFamilly** is null~~ no need to this, pymupdf handles it already and this will be the users choice
~~* Identify language (for translation purposes) if language identifier is set to 'auto' we will run a quick check on what language we are working on.~~
> Nah we aint doing that let the user tell what the language is coming from
* Add black boxes on the spots where we had the previous languages (dim of black boxes should be personalized between 0
  to 1, eg:  0.6)
* Translate (Source language > Target Language), maybe using an LLM or traditional AI
* Output PDF

The things listed above in `Initial Idea` are the **MVP** everything else is just a feature.

- Once everything is done we should create a CICD that builds this app in to a uv build running tests and looking for at
  least 90% coverage



## My Thoughts

This is just a recopilation of the stuff i want to do before i make this repo public, if you are seeing this stop it,
look for the latest version

### Possible outcomes

* I scanned a big pdf let's say 500-1000 pages long and maybe it fails in page 984, so now i have to redo the run all
  over again depending on the machine this could have taken 5s or 5 minutes, let's try to focus on solving this problem
  in the future.
* LLM could fail to evaluate slangs or common prhases said in other language and ruin the translation, let's look
  further in to it
* The font size seems to differ from it's neighbors while making a quick check you can tell that the fontSize has been
  the same the whole paragraph

### Stuff that might be needed

* By now i will keep it simple and just do a gray/dark box behind the text we are replacing, but i believe we can go a
  step further and take the color surrounding that text and replace it so it looks fancier.

### LLM Usage?

Maybe we won't need an LLM for such a simple task, maybe some already written ways to do translations is enough, let's
take a look further in to this
