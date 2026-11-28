from setuptools import setup

setup(
    name="buzzline",
    version="0.1.0",
    packages=[],
    py_modules=["app"],
    install_requires=[
        "Flask>=3.1,<4",
        "Pillow>=11.0",
        "workers-py",
        "workers-runtime-sdk",
    ],
)
