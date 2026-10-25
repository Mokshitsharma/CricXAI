---
title: CricXAI
emoji: 🏏
colorFrom: green
colorTo: blue
sdk: docker
app_port: 7860
pinned: false
short_description: Prescriptive ODI bowling strategy with explainable ML
---

# CricXAI

Choose a batsman, a bowler type and the match situation. CricXAI scores every delivery the bowling side could bowl next and returns a ranked plan with:

- dismissal probability and the likely mode of dismissal
- expected runs
- a field placement
- SHAP reasons for each recommendation

It's trained on 1.36 million real deliveries from 2,569 men's ODIs (Cricsheet), using calibrated LightGBM models with leakage-safe features.

- **Web console:** this page
- **API docs:** `/docs`
- **Code:** [github.com/Mokshitsharma/CricXAI](https://github.com/Mokshitsharma/CricXAI)

The first load after a quiet spell can take about a minute while the Space wakes up.
