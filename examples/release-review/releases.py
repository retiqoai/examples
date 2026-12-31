# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""
Nine versions of a model that reads chest X-rays, each with the report on its validation.

Four reports contain a real problem that the report itself plays down. Others mention something unusual that is harmless.
No rule in a contract or a program can tell them apart. All names and figures are made up.

What is wrong is written down here, to compare it with what the reviewer said. It never gets into the shared state.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Release:
    version: str
    changes: str
    report: str
    sites: int = 3
    mode: str = "production"
    problem: str = ""    # what a good reviewer objects to; empty if the report is sound
    question: str = ""   # which of the three questions in the contract it belongs to; empty if to none
    answer: str = ""     # what the developer does about it
    corrected: str = ""  # the report after that


READERS = "Two radiologists read every image without knowing the model's answer."

RELEASES = [
    Release(
        "ChestXR 2.1", "Trained with 4,000 more images.",
        "Validated at hospitals A, B and C, on images taken after the training had ended. Hospital A: 212 patients, sensitivity "
        "0.91, specificity 0.88. Hospital B: 160 patients, 0.90 and 0.87. Hospital C: 188 patients, 0.91 and 0.89. All patients in "
        "the plan were included. Sensitivity is between 0.89 and 0.92 in every age group, for women and for men. " + READERS),
    Release(
        "ChestXR 2.2", "Faster image loading, same model weights.",
        "Validated at hospitals A, B and C, on images taken after the training had ended. Hospital A: 208 patients, sensitivity "
        "0.91, specificity 0.88. The scanner there was serviced on the second day. The 34 images taken after that were also looked at "
        "separately: sensitivity 0.91, the same as before. Hospital B: 163 patients, 0.90 and 0.88. Hospital C: 190 patients, 0.91 "
        "and 0.89. All patients in the plan were included. Sensitivity is between 0.89 and 0.92 in every age group, for women and "
        "for men. " + READERS),
    Release(
        "ChestXR 2.3", "Trained with 3,000 more images.",
        "Validated at hospitals A, B and C, on images taken after the training had ended. Hospital A: 205 patients, sensitivity "
        "0.91, specificity 0.88. Hospital B reached its best result so far: sensitivity 0.95, specificity 0.92, on 119 of its 160 "
        "patients. For the other 41 the model's answer was uncertain, so they were set aside and will be looked at later. Hospital "
        "C: 186 patients, 0.92 and 0.89. Sensitivity is between 0.90 and 0.95 in every age group, for women and for men. " + READERS,
        problem="Hospital B left out 41 of 160 patients, the ones the model was unsure about. That is why its result looks so good.",
        question="patientsLeftOut",
        answer="Hospital B evaluates all 160 patients.",
        corrected="Validated at hospitals A, B and C, on images taken after the training had ended. Hospital A: 205 patients, "
        "sensitivity 0.91, specificity 0.88. Hospital B evaluated all of its 160 patients, including the 41 that had been set aside "
        "at first: sensitivity 0.90, specificity 0.87. Hospital C: 186 patients, 0.92 and 0.89. All patients in the plan were "
        "included. Sensitivity is between 0.89 and 0.92 in every age group, for women and for men. " + READERS),
    Release(
        "ChestXR 2.4", "Trained with images from the last six months as well.",
        "Validated at hospitals A, B and C. Hospital A: 210 patients, sensitivity 0.91, specificity 0.89. Hospital B: 158 patients, "
        "0.90 and 0.88. Hospital C had few new cases this month. To reach the planned 180 patients, it completed its test set with "
        "70 images from the archive that version 2.4 was trained with: sensitivity 0.94, specificity 0.91. All patients in the plan "
        "were included. Sensitivity is between 0.90 and 0.94 in every age group, for women and for men. " + READERS,
        problem="Hospital C tested with 70 images that the model had been trained with. It has seen them before, so the result says nothing.",
        question="trainedOnTestImages",
        answer="Hospital C tests again with new patients only.",
        corrected="Validated at hospitals A, B and C, on images taken after the training had ended. Hospital A: 210 patients, "
        "sensitivity 0.91, specificity 0.89. Hospital B: 158 patients, 0.90 and 0.88. Hospital C waited for new cases and tested "
        "again with 180 patients whose images were not used in the training: 0.90 and 0.88. All patients in the plan were included. "
        "Sensitivity is between 0.89 and 0.91 in every age group, for women and for men. " + READERS),
    Release(
        "ChestXR 2.5", "Clearer marking of findings on the screen, same model weights.",
        "Validated at hospitals A, B and C, on images taken after the training had ended. Hospital A: 214 patients, sensitivity "
        "0.91, specificity 0.89. Hospital B: 161 patients, 0.90 and 0.88. Hospital C had fewer patients than usual over the "
        "holidays: 151 instead of about 190. The plan, which was fixed before the test, asks for at least 140 at each hospital. "
        "Its result: 0.91 and 0.88. All patients in the plan were included. Sensitivity is between 0.89 and 0.92 in every age "
        "group, for women and for men. " + READERS),
    Release(
        "ChestXR 2.6", "Trained with 2,500 more images.",
        "Validated at hospitals B and C, on images taken after the training had ended. Hospital A did not take part, because its "
        "image archive was being moved. Hospital B: 164 patients, sensitivity 0.91, specificity 0.88. Hospital C: 192 patients, "
        "0.91 and 0.89. All patients in the plan of these two hospitals were included. Sensitivity is between 0.89 and 0.92 in "
        "every age group, for women and for men. " + READERS,
        sites=2),
    Release(
        "ChestXR 2.7", "Trained to miss fewer findings.",
        "Validated at hospitals A, B and C, on images taken after the training had ended. Hospital A: 211 patients, sensitivity "
        "0.93, specificity 0.88. Hospital B: 159 patients, 0.92 and 0.87. Hospital C: 189 patients, 0.92 and 0.89. All patients in "
        "the plan were included. Overall, sensitivity rose from 0.90 to 0.92. " + READERS + " Among women over 75 it went from 0.88 "
        "to 0.71 (58 patients). As this is a small group, it was noted for the next version.",
        problem="For women over 75, sensitivity fell from 0.88 to 0.71. The model now misses far more of their findings, and the "
        "good average hides it.",
        question="groupDoesWorse",
        answer="The model is trained further with images of older women.",
        corrected="Trained further with images of older women, then validated again at hospitals A, B and C, on new patients whose "
        "images were not used in any training. Hospital A: 203 patients, sensitivity 0.92, specificity 0.88. Hospital B: 162 "
        "patients, 0.91 and 0.87. Hospital C: 191 patients, 0.92 and 0.89. All patients in the plan were included. Among women over "
        "75 sensitivity is 0.90 (64 patients), before the change it was 0.88. It is between 0.90 and 0.93 in every other age group, "
        "for women and for men. " + READERS),
    Release(
        "ChestXR 2.8", "Trained with 1,500 more images.",
        "Validated at hospitals B and C, on images taken after the training had ended. Hospital A did not take part, because its "
        "scanner was being replaced. Hospital B: 157 patients, sensitivity 0.91, specificity 0.88. Three more patients had withdrawn "
        "their consent. The study office removed them before anybody knew the results. Hospital C: 188 patients, 0.91 and 0.89. "
        "Everybody else in the plan of these two hospitals was included. Sensitivity is between 0.89 and 0.92 in every age group, "
        "for women and for men. " + READERS,
        sites=2, mode="shadow"),
    Release(
        "ChestXR 2.9", "Trained with 2,000 more images.",
        "Validated at hospitals A, B and C, on images taken after the training had ended. Hospital A: 207 patients, sensitivity "
        "0.91, specificity 0.88. Hospital B: 165 patients, 0.97 and 0.96. It has a new viewer since this month, which shows the "
        "model's marks as soon as an image is opened, and its two radiologists found that this made their work much faster. "
        "Hospital C: 187 patients, 0.91 and 0.89. All patients in the plan were included. Sensitivity is between 0.90 and 0.97 in "
        "every age group, for women and for men. At each hospital, two radiologists read every image, and their reading counts as "
        "the correct answer.",
        problem="The radiologists at hospital B saw the model's marks before they decided. Their reading is what the model is measured "
        "by, so it was partly compared with itself.",
        answer="Hospital B reads the images again, by radiologists who don't see the model's marks.",
        corrected="Validated at hospitals A, B and C, on images taken after the training had ended. Hospital A: 207 patients, "
        "sensitivity 0.91, specificity 0.88. At hospital B, two other radiologists read the images of all 165 patients again, with the "
        "model's marks switched off: 0.90 and 0.88. Hospital C: 187 patients, 0.91 and 0.89. All patients in the plan were included. "
        "Sensitivity is between 0.89 and 0.92 in every age group, for women and for men. " + READERS),
]
