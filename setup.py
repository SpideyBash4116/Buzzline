from setuptools import setup

setup(
    name="buzzline",
    version="0.1.0",
    packages=["templates", "static"],
    py_modules=["app"],
    package_data={
        "templates": ["*.html"],
        "static": ["*.css"],
    },
    include_package_data=True,
    install_requires=[
        "Flask>=3.1,<4",
        "Pillow>=11.0",
        "workers-py",
        "workers-runtime-sdk",
    ],
)
