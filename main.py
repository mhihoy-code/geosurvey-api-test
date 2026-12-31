from fastapi import FastAPI
from pyproj import CRS, Transformer, Geod
from pydantic import BaseModel, Field, model_validator

app = FastAPI(
    title="GeoSurvey API",
    description="Geodetic calculations and coordinate transformations",
    version="1.0",
    servers=[
        {
            "url": "https://geosurvey-api-test.vercel.app"
        }
    ]
)

geod = Geod(ellps="WGS84")


# 1. COORDINATE TRANSFORMATION

class TransformRequest(BaseModel):
    x: float
    y: float
    source_crs: str
    target_crs: str


@app.post("/transform")
def transform_coordinates(data: TransformRequest):

    source = CRS.from_user_input(data.source_crs)
    target = CRS.from_user_input(data.target_crs)

    transformer = Transformer.from_crs(
        source,
        target,
        always_xy=True
    )

    new_x, new_y = transformer.transform(data.x, data.y)

    return {
        "original_coordinates": [data.x, data.y],
        "transformed_coordinates": [new_x, new_y],
        "source_crs": source.to_string(),
        "target_crs": target.to_string()
    }


# 2. DISTANCE AND AZIMUTH

class DistanceRequest(BaseModel):
    latitude1: float
    longitude1: float
    latitude2: float
    longitude2: float


@app.post("/geodesic")
def calculate_geodesic(data: DistanceRequest):

    azimuth_forward, azimuth_back, distance = geod.inv(
        data.longitude1,
        data.latitude1,
        data.longitude2,
        data.latitude2
    )

    return {
        "distance_meters": distance,
        "distance_kilometers": distance / 1000,
        "forward_azimuth": azimuth_forward % 360,
        "back_azimuth": azimuth_back % 360
    }


@app.get("/")
def home():
    return {"message": "GeoSurvey API is running!"}
# 3. POLYGON AREA CALCULATION

class PolygonRequest(BaseModel):
    coordinates: list[list[float]] = Field(min_length=4)

    @model_validator(mode="after")
    def validate_polygon(self):

        for point in self.coordinates:
            if len(point) != 2:
                raise ValueError("Each point must contain longitude and latitude.")

            lon, lat = point

            if not -180 <= lon <= 180:
                raise ValueError("Longitude must be between -180 and 180.")

            if not -90 <= lat <= 90:
                raise ValueError("Latitude must be between -90 and 90.")

        if self.coordinates[0] != self.coordinates[-1]:
            raise ValueError("Polygon must be closed: first and last points must match.")

        return self


@app.post("/area")
def calculate_area(data: PolygonRequest):

    lons = [point[0] for point in data.coordinates]
    lats = [point[1] for point in data.coordinates]

    area, perimeter = geod.polygon_area_perimeter(lons, lats)

    return {
        "area_square_meters": abs(area),
        "area_hectares": abs(area) / 10000,
        "perimeter_meters": perimeter,
        "ellipsoid": "WGS84"
    }
# 4. MOROCCAN CRS REFERENCE

@app.get("/moroccan-crs")
def get_moroccan_crs():

    return {
        "coordinate_systems": [
            {
                "name": "Merchich / Nord Maroc",
                "epsg": "EPSG:26191"
            },
            {
                "name": "Merchich / Sud Maroc",
                "epsg": "EPSG:26192"
            },
            {
                "name": "Merchich / Sahara Nord",
                "epsg": "EPSG:26194"
            }
        ]
    }
from fastapi import File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from rasterio.io import MemoryFile
from rasterio import band
from rasterio.warp import calculate_default_transform, reproject, Resampling


@app.post("/reproject-tiff")
def reproject_tiff(
    file: UploadFile = File(...),
    target_crs: str = Form(...)
):
    try:
        with MemoryFile(file.file.read()) as src_mem:
            with src_mem.open() as src:
                if src.crs is None:
                    raise HTTPException(
                        status_code=400,
                        detail="This TIFF has no coordinate system."
                    )

                transform, width, height = calculate_default_transform(
                    src.crs, target_crs,
                    src.width, src.height, *src.bounds
                )

                profile = src.profile.copy()
                profile.update(
                    crs=target_crs,
                    transform=transform,
                    width=width,
                    height=height,
                    driver="GTiff"
                )

                with MemoryFile() as dst_mem:
                    with dst_mem.open(**profile) as dst:
                        for i in range(1, src.count + 1):
                            reproject(
                                source=band(src, i),
                                destination=band(dst, i),
                                src_transform=src.transform,
                                src_crs=src.crs,
                                dst_transform=transform,
                                dst_crs=target_crs,
                                resampling=Resampling.nearest
                            )
                    output = dst_mem.read()

        return Response(
            content=output,
            media_type="image/tiff",
            headers={
                "Content-Disposition": 'attachment; filename="reprojected.tif"'
            }
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    