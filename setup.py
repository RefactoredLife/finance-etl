from setuptools import find_packages, setup


setup(
    name="finance-etl",
    version="0.1.0",
    description="Personal finance ETL utilities for importing brokerage and credit-card statements.",
    packages=find_packages(include=["app", "app.*"]),
    include_package_data=True,
    package_data={"app": ["project.toml"]},
    install_requires=[
        "fastapi",
        "google-generativeai",
        "gspread",
        "oauth2client",
        "jpype1",
        "pandas",
        "pypdf",
        "sqlalchemy",
        "pymongo",
        "pymysql",
        "pydantic-settings",
        "python-dotenv",
        "redis",
        "requests",
        "tabula-py",
        "uvicorn",
        "python-multipart",
    ],
    python_requires=">=3.11",
)
