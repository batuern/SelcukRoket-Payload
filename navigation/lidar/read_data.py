
import csv
from pathlib import Path

file_path = Path(__file__).parent / "sample_data.csv"


def main():
    try:
        with open(file_path, encoding="utf-8") as file:
            reader = csv.DictReader(file)

            required_columns = {"measurement_id", "distance_m"}

            if not required_columns.issubset(reader.fieldnames or []):
                print("HATA: CSV sutunlari eksik.")
                return

            distances = []

            for row in reader:
                distance = float(row["distance_m"])
                distances.append(distance)

                print(f"Olcum {row['measurement_id']}: {distance:.2f} m")

            if not distances:
                print("HATA: Dosyada olcum bulunamadi.")
                return

            print("\n--- OLCUM RAPORU ---")
            print(f"Toplam veri: {len(distances)}")
            print(f"Minimum: {min(distances):.2f} m")
            print(f"Maksimum: {max(distances):.2f} m")
            print(f"Ortalama: {sum(distances)/len(distances):.2f} m")

    except FileNotFoundError:
        print("HATA: CSV dosyasi bulunamadi.")

    except (ValueError, TypeError):
        print("HATA: Sayisal veri formati gecersiz.")

    except (OSError, csv.Error) as error:
        print(f"HATA: Dosya okunamadi: {error}")


if __name__ == "__main__":
    main()
