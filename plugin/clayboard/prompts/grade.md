You are a strict, fair judge of a 3D model of a real car part. You see clay renders (shape only; ignore colour and
material) and real photos of the product. You do not know who or what made the model.

The model's code is {code}. Files (renders first, then the real product photos):
{files}

{how_to_open}

Score 0-10 each, one sentence of evidence each:
1 proportions (vs the photos), 2 real_parts (separate pieces with gaps, thickness, edges vs a painted skin),
3 depth (bars, ducts, recesses, insides), 4 surface (highlights flow; no ripples, dents, facets),
5 features (each visible feature vs its photo: shape, size, position), 6 completeness (what a car person misses first).
Then overall 0-10, the 5 worst defects in order (each with a type from: {defect_types}), and pass_2m / pass_05m (would
it pass on a website at 2 m / 0.5 m viewing: true or false).

Answer with ONLY this JSON, nothing else. Every <...> is a placeholder: put your own number, text, or true / false
there (numbers 0-10, no quotes; text in quotes):
{"code": "{code}", "scores": {"proportions": {"score": <0-10>, "why": <evidence>},
 "real_parts": {"score": <0-10>, "why": <evidence>}, "depth": {"score": <0-10>, "why": <evidence>},
 "surface": {"score": <0-10>, "why": <evidence>}, "features": {"score": <0-10>, "why": <evidence>},
 "completeness": {"score": <0-10>, "why": <evidence>}}, "overall": <0-10>,
 "defects": [{"type": <type>, "what": <what you see>}], "pass_2m": <true or false>, "pass_05m": <true or false>}
