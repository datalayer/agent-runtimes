# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""
Model prediction script for the Iris dataset.
"""

# Run in a runtime by main.py, where Iris, model and the request's fields are defined.
# ruff: noqa: F821

import numpy as np

data = Iris(
    sepal_length=sepal_length,
    sepal_width=sepal_width,
    petal_length=petal_length,
    petal_width=petal_width,
)
features = np.array(
    [[data.sepal_length, data.sepal_width, data.petal_length, data.petal_width]]
)
prediction = model.predict(features)[0]
