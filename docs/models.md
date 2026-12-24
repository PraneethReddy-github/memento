# Recognition models

All models run on your computer. They are downloaded once, when you ask for it, and checked against a fixed SHA-256
fingerprint before they are used.

| Pack   | Size   | Model                                                                                 | Purpose                           | Licence    |
| ------ | ------ | ------------------------------------------------------------------------------------- | --------------------------------- | ---------- |
| Faces  | 39 MB  | [YuNet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet)   | Finds faces                       | MIT        |
|        |        | [SFace](https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface) | Describes a face with 128 numbers | Apache-2.0 |
| Scenes | 352 MB | [CLIP ViT-B/32](https://github.com/openai/CLIP), image part                           | Categories, similar pictures      | MIT        |
| Search | 254 MB | CLIP ViT-B/32, text part                                                              | Search by description             | MIT        |

InsightFace models are often more accurate, but their licence forbids commercial use, so Memento does not include them.

The makers of CLIP [advise against](https://github.com/openai/CLIP/blob/main/model-card.md) using it to identify people.
Memento uses it only for scenes, never for faces.

## How often faces are confused

Measured with 949 faces from 374 openly licensed photos (Open Images), 446,124 pairs of different people. The number says
how often two strangers reach the similarity:

| Similarity | Pairs of strangers | Used for                                    |
| ---------- | ------------------ | ------------------------------------------- |
| 0.45       | 1 in 1,200         |                                             |
| 0.50       | 1 in 4,000         | Setting “broad”; grouping of unknown people |
| 0.55       | 1 in 11,000        | Setting “balanced”, the default             |
| 0.60       | 1 in 50,000        | Setting “strict”                            |
| 0.65       | 1 in 450,000       |                                             |

Read this with care:

- An event with 5,000 faces has many pairs, so some confusion is likely. This is why you confirm each person.
- The sample is small and not balanced. Error rates differ between age groups, skin tones, light and camera angles. We
  have not measured these differences.
- Relatives, twins and children look more alike than strangers.
- Faces that are small, turned away, blurred or covered are often missed. Memento prefers to miss a photo rather than
  show it to the wrong person.

## Categories

With the default threshold of 0.6, between 70 % and 96 % of the suggestions were right for wildlife, food, transport,
cityscapes, architecture, landscapes and water in a small test. Many pictures get no category, above all in “nature”.
Categories are suggestions: they never share anything by themselves.

## Videos

Memento looks at one picture every two seconds and at changes of the scene. Someone who is visible only briefly can be
missed. The start of an appearance can be up to one second early.
